"""Transformateur ETL déterministe des ressources FHIR R4 validées vers OMOP CDM 5.4."""

from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.terminology.uris import URI_CS_PEV_VACCINES, URI_PATIENT_MPI

if TYPE_CHECKING:
    from src.omop_etl.schemas import OmopMappingConfig
    from src.omop_etl.vocab import OmopVocabularyLookup


@dataclass
class OmopTransformedDataset:
    """Jeu complet de tables OMOP CDM 5.4 prêtes au chargement DuckDB / PostgreSQL / Parquet."""

    tables: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    dhis2_indicators: list[dict[str, Any]] = field(default_factory=list)
    crosswalk: list[dict[str, Any]] = field(default_factory=list)
    expected_fhir_counts: dict[str, int] = field(default_factory=dict)


def _extract_id(ref: Any) -> str:
    """Extrait l'ID logique depuis un objet Reference FHIR `{'reference': 'Type/id'}`."""
    raw = str(ref.get("reference") or "") if isinstance(ref, dict) else str(ref or "")
    return raw.split("/", 1)[-1] if "/" in raw else raw


def _parse_iso_date(raw: Any, fallback: str = "2025-01-01") -> dt.date:
    """Extrait un `datetime.date` depuis une date ou datetime ISO FHIR."""
    text = str(raw or "").strip()
    if len(text) >= 10:
        try:
            return dt.date.fromisoformat(text[:10])
        except ValueError:
            pass
    if len(text) == 4 and text.isdigit():
        return dt.date(int(text), 7, 1)
    return dt.date.fromisoformat(fallback)


def _parse_iso_datetime(raw: Any, fallback_date: dt.date) -> dt.datetime:
    """Extrait un `datetime.datetime` naïf UTC (compatible TIMESTAMP SQL OMOP)."""
    text = str(raw or "").strip()
    if text and "T" in text:
        clean = text.replace("Z", "+00:00")
        try:
            parsed = dt.datetime.fromisoformat(clean)
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(dt.UTC).replace(tzinfo=None)
            return parsed
        except ValueError:
            pass
    return dt.datetime(fallback_date.year, fallback_date.month, fallback_date.day, 0, 0, 0)


def _truncate(value: Any, max_len: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:max_len]


def load_validated_fhir_resources(
    validated_dir: Path,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Charge séparément les ressources cliniques validées et les `MeasureReport` DHIS2."""
    val_dir = Path(validated_dir)
    if not val_dir.exists():
        raise FileNotFoundError(f"Répertoire des Bundles FHIR validés introuvable : {val_dir}")

    clinical_by_type: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    measure_reports: dict[str, dict[str, Any]] = {}

    for sub_name in ("bundles", "measure_reports"):
        sub_dir = val_dir / sub_name
        if not sub_dir.exists():
            continue
        for bfile in sorted(sub_dir.glob("*.json")):
            bundle = json.loads(bfile.read_text(encoding="utf-8"))
            for entry in bundle.get("entry", []):
                res = entry.get("resource") if isinstance(entry, dict) else None
                if not isinstance(res, dict):
                    continue
                rt = str(res.get("resourceType") or "")
                res_id = str(res.get("id") or "")
                if not rt or not res_id:
                    continue
                if rt == "MeasureReport":
                    measure_reports[res_id] = res
                else:
                    clinical_by_type[rt][res_id] = res

    ordered_clinical = {
        rt: [bucket[k] for k in sorted(bucket)] for rt, bucket in clinical_by_type.items()
    }
    ordered_mr = [measure_reports[k] for k in sorted(measure_reports)]
    return ordered_clinical, ordered_mr


def transform_fhir_to_omop(
    validated_dir: Path,
    vocab: OmopVocabularyLookup,
    config: OmopMappingConfig,
    immunization_procedure_trace: bool | None = None,
) -> OmopTransformedDataset:
    """Exécute la transformation ETL déterministe FHIR R4 -> OMOP CDM 5.4.

    Respecte strictement :
    - `INV-04` : aucun `MeasureReport` n'entre dans les tables cliniques OMOP ; tous les
      agrégats DHIS2 sont isolés dans `dhis2_indicators` (`gold_dhis2_indicators.parquet`).
    - Conservation de tous les `*_source_value` et `*_source_concept_id`.
    - Affectation explicite du `concept_id = 0` à tout concept non apparié.
    - `TogoImmunization` -> `DRUG_EXPOSURE` avec `drug_type_concept_id = 32827` (EHR encounter record).
    """
    clinical, measure_reports = load_validated_fhir_resources(validated_dir)
    trace_imm_proc = (
        immunization_procedure_trace
        if immunization_procedure_trace is not None
        else config.immunization_procedure_trace
    )
    ehr_type_id = config.type_concepts.get("ehr_encounter_record", 32827)
    imm_drug_type_id = config.type_concepts.get("immunization_drug_type", 32827)
    period_type_id = config.type_concepts.get("ehr_record", 32817)

    # --- Valeurs par défaut externalisées (configurable via YAML) ---
    fallback_birth_date = config.default_dates.get("fallback_birth_date", "1990-01-01")
    fallback_encounter_date = config.default_dates.get("fallback_encounter_date", "2025-01-01")
    fallback_obs_period_start = config.default_dates.get("fallback_obs_period_start", "2025-01-01")
    fallback_obs_period_end = config.default_dates.get("fallback_obs_period_end", "2025-12-31")
    default_drug_quantity = float(config.default_quantities.get("drug_quantity", 1.0))
    default_drug_days_supply = int(config.default_quantities.get("drug_days_supply", 1))
    default_procedure_quantity = int(config.default_quantities.get("procedure_quantity", 1))
    default_race_concept_id = config.default_concepts.get("race_concept_id", 0)
    default_ethnicity_concept_id = config.default_concepts.get("ethnicity_concept_id", 0)
    default_condition_status_concept_id = config.default_concepts.get(
        "condition_status_concept_id", 0
    )
    default_gender_source_concept_id = config.default_concepts.get("gender_source_concept_id", 0)
    default_race_source_concept_id = config.default_concepts.get("race_source_concept_id", 0)
    default_ethnicity_source_concept_id = config.default_concepts.get(
        "ethnicity_source_concept_id", 0
    )
    default_procedure_source_concept_id = config.default_concepts.get(
        "procedure_source_concept_id", 0
    )
    default_modifier_concept_id = config.default_concepts.get("modifier_concept_id", 0)
    default_operator_concept_id_numeric = config.default_concepts.get(
        "operator_concept_id_numeric", 4172703
    )
    default_operator_concept_id_null = config.default_concepts.get("operator_concept_id_null", 0)
    default_start_date = dt.date.fromisoformat(fallback_obs_period_start)
    default_end_date = dt.date.fromisoformat(fallback_obs_period_end)

    crosswalk: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. LOCATION & CARE_SITE (depuis TogoLocation + TogoOrganization)
    # ------------------------------------------------------------------
    org_by_id = {str(o["id"]): o for o in clinical.get("Organization", [])}
    org_id_to_district: dict[str, str] = {}
    for oid, org in org_by_id.items():
        for ident in org.get("identifier", []):
            if isinstance(ident, dict) and str(ident.get("system") or "").endswith("/sid/district"):
                org_id_to_district[oid] = str(ident.get("value") or "")
                break

    location_rows: list[dict[str, Any]] = []
    location_key_to_id: dict[str, int] = {}

    def _get_or_create_location(
        district: str | None,
        state: str | None,
        city: str | None,
        lat: float | None = None,
        lon: float | None = None,
        source_val: str | None = None,
    ) -> int:
        key = f"{state or ''}|{district or ''}|{city or ''}"
        if key in location_key_to_id:
            return location_key_to_id[key]
        loc_id = len(location_rows) + 1
        location_key_to_id[key] = loc_id
        location_rows.append(
            {
                "location_id": loc_id,
                "address_1": None,
                "address_2": None,
                "city": _truncate(city, 50),
                "state": _truncate(state, 20),
                "zip": None,
                "county": _truncate(district, 50),
                "location_source_value": _truncate(source_val or district or state or "TG", 50),
                "country_concept_id": config.country_concept_id,
                "country_source_value": "TG",
                "latitude": lat,
                "longitude": lon,
            }
        )
        return loc_id

    care_site_rows: list[dict[str, Any]] = []
    care_site_by_loc_fhir: dict[str, int] = {}
    care_site_by_org_fhir: dict[str, int] = {}

    for loc_res in clinical.get("Location", []):
        loc_fhir_id = str(loc_res["id"])
        addr = loc_res.get("address") if isinstance(loc_res.get("address"), dict) else {}
        pos = loc_res.get("position") if isinstance(loc_res.get("position"), dict) else {}
        omop_loc_id = _get_or_create_location(
            district=addr.get("district"),
            state=addr.get("state"),
            city=addr.get("city"),
            lat=float(pos["latitude"]) if pos.get("latitude") is not None else None,
            lon=float(pos["longitude"]) if pos.get("longitude") is not None else None,
            source_val=addr.get("district") or loc_fhir_id,
        )

        fosa_code = loc_fhir_id
        for ident in loc_res.get("identifier", []):
            if isinstance(ident, dict) and ident.get("value"):
                fosa_code = str(ident["value"])
                break

        pos_code = ""
        for t_entry in loc_res.get("type", []):
            codings = t_entry.get("coding", []) if isinstance(t_entry, dict) else []
            if codings and isinstance(codings[0], dict) and codings[0].get("code"):
                pos_code = str(codings[0]["code"])
                break

        cs_id = len(care_site_rows) + 1
        care_site_rows.append(
            {
                "care_site_id": cs_id,
                "care_site_name": _truncate(loc_res.get("name"), 255),
                "place_of_service_concept_id": config.place_of_service_concepts.get(pos_code, 0),
                "location_id": omop_loc_id,
                "care_site_source_value": _truncate(fosa_code, 50),
                "place_of_service_source_value": _truncate(pos_code, 50),
            }
        )
        care_site_by_loc_fhir[loc_fhir_id] = cs_id
        managing_org_id = _extract_id(loc_res.get("managingOrganization"))
        if managing_org_id:
            care_site_by_org_fhir[managing_org_id] = cs_id
        crosswalk.append(
            {
                "omop_table": "care_site",
                "omop_id": cs_id,
                "fhir_resource_type": "Location",
                "fhir_id": loc_fhir_id,
            }
        )

    # ------------------------------------------------------------------
    # 2. PERSON (depuis TogoPatient)
    # ------------------------------------------------------------------
    person_rows: list[dict[str, Any]] = []
    person_id_by_fhir: dict[str, int] = {}

    for pat_res in clinical.get("Patient", []):
        pat_fhir_id = str(pat_res["id"])
        p_id = len(person_rows) + 1
        person_id_by_fhir[pat_fhir_id] = p_id

        gender_str = str(pat_res.get("gender") or "unknown").lower()
        gender_cid = config.gender_concepts.get(gender_str, 0)
        bdate = _parse_iso_date(pat_res.get("birthDate"), fallback=fallback_birth_date)

        mpi_source = pat_fhir_id
        for ident in pat_res.get("identifier", []):
            if isinstance(ident, dict) and ident.get("system") == URI_PATIENT_MPI:
                mpi_source = str(ident.get("value") or pat_fhir_id)
                break

        pat_loc_id: int | None = None
        addresses = pat_res.get("address")
        if isinstance(addresses, list) and addresses and isinstance(addresses[0], dict):
            a0 = addresses[0]
            pat_loc_id = _get_or_create_location(
                district=a0.get("district"),
                state=a0.get("state"),
                city=a0.get("city"),
                source_val=a0.get("district") or a0.get("state"),
            )

        person_rows.append(
            {
                "person_id": p_id,
                "gender_concept_id": gender_cid,
                "year_of_birth": bdate.year,
                "month_of_birth": bdate.month,
                "day_of_birth": bdate.day,
                "birth_datetime": dt.datetime(bdate.year, bdate.month, bdate.day, 0, 0, 0),
                "race_concept_id": default_race_concept_id,
                "ethnicity_concept_id": default_ethnicity_concept_id,
                "location_id": pat_loc_id,
                "provider_id": None,
                "care_site_id": None,
                "person_source_value": _truncate(mpi_source, 64),
                "gender_source_value": _truncate(gender_str, 50),
                "gender_source_concept_id": default_gender_source_concept_id,
                "race_source_value": None,
                "race_source_concept_id": default_race_source_concept_id,
                "ethnicity_source_value": None,
                "ethnicity_source_concept_id": default_ethnicity_source_concept_id,
            }
        )
        crosswalk.append(
            {
                "omop_table": "person",
                "omop_id": p_id,
                "fhir_resource_type": "Patient",
                "fhir_id": pat_fhir_id,
            }
        )

    # ------------------------------------------------------------------
    # 3. VISIT_OCCURRENCE & OBSERVATION_PERIOD (depuis TogoEncounter)
    # ------------------------------------------------------------------
    visit_rows: list[dict[str, Any]] = []
    visit_id_by_fhir: dict[str, int] = {}
    visit_date_by_id: dict[int, dt.date] = {}
    person_visit_dates: dict[int, list[dt.date]] = defaultdict(list)
    person_first_care_site: dict[int, int] = {}

    for enc_res in clinical.get("Encounter", []):
        enc_fhir_id = str(enc_res["id"])
        pat_fhir_id = _extract_id(enc_res.get("subject"))
        p_id = person_id_by_fhir.get(pat_fhir_id)
        if p_id is None:
            continue

        v_id = len(visit_rows) + 1
        visit_id_by_fhir[enc_fhir_id] = v_id

        period = enc_res.get("period") if isinstance(enc_res.get("period"), dict) else {}
        start_d = _parse_iso_date(period.get("start"), fallback=fallback_encounter_date)
        end_d = _parse_iso_date(period.get("end"), fallback=start_d.isoformat())
        if end_d < start_d:
            end_d = start_d
        start_dt = _parse_iso_datetime(period.get("start"), start_d)
        end_dt = _parse_iso_datetime(period.get("end"), end_d)
        if end_dt < start_dt:
            end_dt = start_dt

        enc_class = enc_res.get("class") if isinstance(enc_res.get("class"), dict) else {}
        act_code = str(enc_class.get("code") or "AMB")
        visit_cid = config.visit_concepts.get(act_code, 9202)

        cs_id: int | None = None
        locs = enc_res.get("location")
        if isinstance(locs, list) and locs and isinstance(locs[0], dict):
            loc_ref_id = _extract_id(locs[0].get("location"))
            cs_id = care_site_by_loc_fhir.get(loc_ref_id)
        if cs_id is None:
            org_ref_id = _extract_id(enc_res.get("serviceProvider"))
            cs_id = care_site_by_org_fhir.get(org_ref_id)

        if cs_id is not None and p_id not in person_first_care_site:
            person_first_care_site[p_id] = cs_id

        visit_rows.append(
            {
                "visit_occurrence_id": v_id,
                "person_id": p_id,
                "visit_concept_id": visit_cid,
                "visit_start_date": start_d,
                "visit_start_datetime": start_dt,
                "visit_end_date": end_d,
                "visit_end_datetime": end_dt,
                "visit_type_concept_id": ehr_type_id,
                "provider_id": None,
                "care_site_id": cs_id,
                "visit_source_value": _truncate(enc_fhir_id, 64),
                "visit_source_concept_id": 0,
                "admitted_from_concept_id": 0,
                "admitted_from_source_value": None,
                "discharged_to_concept_id": 0,
                "discharged_to_source_value": None,
                "preceding_visit_occurrence_id": None,
            }
        )
        visit_date_by_id[v_id] = start_d
        person_visit_dates[p_id].extend([start_d, end_d])
        crosswalk.append(
            {
                "omop_table": "visit_occurrence",
                "omop_id": v_id,
                "fhir_resource_type": "Encounter",
                "fhir_id": enc_fhir_id,
            }
        )

    for prow in person_rows:
        prow["care_site_id"] = person_first_care_site.get(prow["person_id"])

    # ------------------------------------------------------------------
    # 4. CONDITION_OCCURRENCE (depuis TogoCondition)
    # ------------------------------------------------------------------
    condition_rows: list[dict[str, Any]] = []
    for cond_res in clinical.get("Condition", []):
        cond_fhir_id = str(cond_res["id"])
        p_id = person_id_by_fhir.get(_extract_id(cond_res.get("subject")))
        if p_id is None:
            continue
        v_id = visit_id_by_fhir.get(_extract_id(cond_res.get("encounter")))

        codings = (
            cond_res.get("code", {}).get("coding", [])
            if isinstance(cond_res.get("code"), dict)
            else []
        )
        res_concept = vocab.resolve_codings(
            codings, preferred_vocabs=("SNOMED", "ICD10"), fallback_domain="Condition"
        )
        source_val = res_concept.source_code or str(cond_res.get("code", {}).get("text") or "")

        fallback_d = visit_date_by_id.get(v_id, default_start_date) if v_id else default_start_date
        start_d = _parse_iso_date(
            cond_res.get("onsetDateTime") or cond_res.get("recordedDate"),
            fallback=fallback_d.isoformat(),
        )
        start_dt = _parse_iso_datetime(cond_res.get("onsetDateTime"), start_d)

        c_id = len(condition_rows) + 1
        condition_rows.append(
            {
                "condition_occurrence_id": c_id,
                "person_id": p_id,
                "condition_concept_id": res_concept.standard_concept_id,
                "condition_start_date": start_d,
                "condition_start_datetime": start_dt,
                "condition_end_date": None,
                "condition_end_datetime": None,
                "condition_type_concept_id": ehr_type_id,
                "condition_status_concept_id": default_condition_status_concept_id,
                "stop_reason": None,
                "provider_id": None,
                "visit_occurrence_id": v_id,
                "visit_detail_id": None,
                "condition_source_value": _truncate(source_val, 100),
                "condition_source_concept_id": res_concept.source_concept_id,
                "condition_status_source_value": None,
            }
        )
        crosswalk.append(
            {
                "omop_table": "condition_occurrence",
                "omop_id": c_id,
                "fhir_resource_type": "Condition",
                "fhir_id": cond_fhir_id,
            }
        )

    # ------------------------------------------------------------------
    # 5. MEASUREMENT & OBSERVATION (depuis TogoObservation, dépliage panels composés)
    # ------------------------------------------------------------------
    measurement_rows: list[dict[str, Any]] = []
    observation_rows: list[dict[str, Any]] = []
    expected_measurement_or_obs = 0

    def _emit_obs_or_meas(
        obs_fhir_id: str,
        p_id: int,
        v_id: int | None,
        eff_d: dt.date,
        eff_dt: dt.datetime,
        codings: list[dict[str, Any]],
        text_label: str,
        vq: dict[str, Any] | None,
        vcc: dict[str, Any] | None,
        vstr: str | None,
    ) -> None:
        nonlocal expected_measurement_or_obs
        expected_measurement_or_obs += 1
        resolved = vocab.resolve_codings(
            codings, preferred_vocabs=("LOINC", "SNOMED"), fallback_domain="Measurement"
        )
        source_val = resolved.source_code or text_label

        val_num = (
            float(vq["value"]) if isinstance(vq, dict) and vq.get("value") is not None else None
        )
        unit_src = str(vq.get("code") or vq.get("unit") or "") if isinstance(vq, dict) else ""
        unit_cid = config.unit_concepts.get(unit_src, 0) if unit_src else 0

        val_cid = 0
        val_src = vstr or ""
        if isinstance(vcc, dict):
            vcc_codings = vcc.get("coding", [])
            if vcc_codings and isinstance(vcc_codings[0], dict):
                vcode = str(vcc_codings[0].get("code") or "")
                val_cid = config.qualitative_value_concepts.get(vcode, 0)
            val_src = str(vcc.get("text") or val_src)
        elif val_num is not None:
            val_src = str(val_num)

        if resolved.domain_id == "Observation":
            o_id = len(observation_rows) + 1
            observation_rows.append(
                {
                    "observation_id": o_id,
                    "person_id": p_id,
                    "observation_concept_id": resolved.standard_concept_id,
                    "observation_date": eff_d,
                    "observation_datetime": eff_dt,
                    "observation_type_concept_id": ehr_type_id,
                    "value_as_number": val_num,
                    "value_as_string": _truncate(val_src if val_num is None else None, 100),
                    "value_as_concept_id": val_cid,
                    "qualifier_concept_id": 0,
                    "unit_concept_id": unit_cid,
                    "provider_id": None,
                    "visit_occurrence_id": v_id,
                    "visit_detail_id": None,
                    "observation_source_value": _truncate(source_val, 100),
                    "observation_source_concept_id": resolved.source_concept_id,
                    "unit_source_value": _truncate(unit_src, 50),
                    "qualifier_source_value": None,
                    "value_source_value": _truncate(val_src, 100),
                    "observation_event_id": None,
                    "obs_event_field_concept_id": None,
                }
            )
            crosswalk.append(
                {
                    "omop_table": "observation",
                    "omop_id": o_id,
                    "fhir_resource_type": "Observation",
                    "fhir_id": obs_fhir_id,
                }
            )
        else:
            m_id = len(measurement_rows) + 1
            measurement_rows.append(
                {
                    "measurement_id": m_id,
                    "person_id": p_id,
                    "measurement_concept_id": resolved.standard_concept_id,
                    "measurement_date": eff_d,
                    "measurement_datetime": eff_dt,
                    "measurement_time": eff_dt.strftime("%H:%M:%S"),
                    "measurement_type_concept_id": ehr_type_id,
                    "operator_concept_id": default_operator_concept_id_numeric
                    if val_num is not None
                    else default_operator_concept_id_null,
                    "value_as_number": val_num,
                    "value_as_concept_id": val_cid,
                    "unit_concept_id": unit_cid,
                    "range_low": None,
                    "range_high": None,
                    "provider_id": None,
                    "visit_occurrence_id": v_id,
                    "visit_detail_id": None,
                    "measurement_source_value": _truncate(source_val, 100),
                    "measurement_source_concept_id": resolved.source_concept_id,
                    "unit_source_value": _truncate(unit_src, 50),
                    "unit_source_concept_id": 0,
                    "value_source_value": _truncate(val_src, 100),
                    "measurement_event_id": None,
                    "meas_event_field_concept_id": None,
                }
            )
            crosswalk.append(
                {
                    "omop_table": "measurement",
                    "omop_id": m_id,
                    "fhir_resource_type": "Observation",
                    "fhir_id": obs_fhir_id,
                }
            )

    for obs_res in clinical.get("Observation", []):
        obs_fhir_id = str(obs_res["id"])
        p_id = person_id_by_fhir.get(_extract_id(obs_res.get("subject")))
        if p_id is None:
            continue
        v_id = visit_id_by_fhir.get(_extract_id(obs_res.get("encounter")))
        fallback_d = visit_date_by_id.get(v_id, default_start_date) if v_id else default_start_date
        eff_d = _parse_iso_date(obs_res.get("effectiveDateTime"), fallback=fallback_d.isoformat())
        eff_dt = _parse_iso_datetime(obs_res.get("effectiveDateTime"), eff_d)

        components = obs_res.get("component")
        if isinstance(components, list) and components:
            for comp in components:
                if not isinstance(comp, dict):
                    continue
                c_codings = (
                    comp.get("code", {}).get("coding", [])
                    if isinstance(comp.get("code"), dict)
                    else []
                )
                c_text = (
                    str(comp.get("code", {}).get("text") or "")
                    if isinstance(comp.get("code"), dict)
                    else ""
                )
                _emit_obs_or_meas(
                    obs_fhir_id=obs_fhir_id,
                    p_id=p_id,
                    v_id=v_id,
                    eff_d=eff_d,
                    eff_dt=eff_dt,
                    codings=c_codings,
                    text_label=c_text,
                    vq=comp.get("valueQuantity"),
                    vcc=comp.get("valueCodeableConcept"),
                    vstr=comp.get("valueString"),
                )
        else:
            codings = (
                obs_res.get("code", {}).get("coding", [])
                if isinstance(obs_res.get("code"), dict)
                else []
            )
            text_label = (
                str(obs_res.get("code", {}).get("text") or "")
                if isinstance(obs_res.get("code"), dict)
                else ""
            )
            _emit_obs_or_meas(
                obs_fhir_id=obs_fhir_id,
                p_id=p_id,
                v_id=v_id,
                eff_d=eff_d,
                eff_dt=eff_dt,
                codings=codings,
                text_label=text_label,
                vq=obs_res.get("valueQuantity"),
                vcc=obs_res.get("valueCodeableConcept"),
                vstr=obs_res.get("valueString"),
            )

    # ------------------------------------------------------------------
    # 6. DRUG_EXPOSURE (TogoMedicationRequest + TogoImmunization)
    # ------------------------------------------------------------------
    drug_rows: list[dict[str, Any]] = []
    procedure_rows: list[dict[str, Any]] = []

    for med_res in clinical.get("MedicationRequest", []):
        med_fhir_id = str(med_res["id"])
        p_id = person_id_by_fhir.get(_extract_id(med_res.get("subject")))
        if p_id is None:
            continue
        v_id = visit_id_by_fhir.get(_extract_id(med_res.get("encounter")))
        med_cc = (
            med_res.get("medicationCodeableConcept")
            if isinstance(med_res.get("medicationCodeableConcept"), dict)
            else {}
        )
        codings = med_cc.get("coding", []) if isinstance(med_cc.get("coding"), list) else []
        res_concept = vocab.resolve_codings(
            codings, preferred_vocabs=("ATC", "SNOMED"), fallback_domain="Drug"
        )
        source_val = res_concept.source_code or str(med_cc.get("text") or "")

        fallback_d = visit_date_by_id.get(v_id, default_start_date) if v_id else default_start_date
        start_d = _parse_iso_date(med_res.get("authoredOn"), fallback=fallback_d.isoformat())
        start_dt = _parse_iso_datetime(med_res.get("authoredOn"), start_d)

        dosages = med_res.get("dosageInstruction")
        sig = (
            str(dosages[0].get("text") or "")
            if isinstance(dosages, list) and dosages and isinstance(dosages[0], dict)
            else None
        )

        d_id = len(drug_rows) + 1
        drug_rows.append(
            {
                "drug_exposure_id": d_id,
                "person_id": p_id,
                "drug_concept_id": res_concept.standard_concept_id,
                "drug_exposure_start_date": start_d,
                "drug_exposure_start_datetime": start_dt,
                "drug_exposure_end_date": start_d,
                "drug_exposure_end_datetime": start_dt,
                "verbatim_end_date": start_d,
                "drug_type_concept_id": ehr_type_id,
                "stop_reason": None,
                "refills": None,
                "quantity": default_drug_quantity,
                "days_supply": default_drug_days_supply,
                "sig": sig,
                "route_concept_id": 0,
                "lot_number": None,
                "provider_id": None,
                "visit_occurrence_id": v_id,
                "visit_detail_id": None,
                "drug_source_value": _truncate(source_val, 100),
                "drug_source_concept_id": res_concept.source_concept_id,
                "route_source_value": None,
                "dose_unit_source_value": None,
            }
        )
        crosswalk.append(
            {
                "omop_table": "drug_exposure",
                "omop_id": d_id,
                "fhir_resource_type": "MedicationRequest",
                "fhir_id": med_fhir_id,
            }
        )

    for imm_res in clinical.get("Immunization", []):
        imm_fhir_id = str(imm_res["id"])
        p_id = person_id_by_fhir.get(_extract_id(imm_res.get("patient")))
        if p_id is None:
            continue
        v_id = visit_id_by_fhir.get(_extract_id(imm_res.get("encounter")))

        vac_cc = imm_res.get("vaccineCode") if isinstance(imm_res.get("vaccineCode"), dict) else {}
        codings = vac_cc.get("coding", []) if isinstance(vac_cc.get("coding"), list) else []

        # Résolution PEV -> ATC (VAL-002) vers Athena sans jamais inventer un concept
        pev_code = ""
        for c in codings:
            if isinstance(c, dict) and c.get("system") == URI_CS_PEV_VACCINES and c.get("code"):
                pev_code = str(c["code"]).strip()
                break
        atc_from_pev = config.pev_to_atc_mapping.get(pev_code)
        if atc_from_pev:
            res_concept = vocab.resolve_code("ATC", atc_from_pev, fallback_domain="Drug")
        else:
            res_concept = vocab.resolve_codings(
                codings, preferred_vocabs=("ATC", "SNOMED"), fallback_domain="Drug"
            )
        source_val = pev_code or res_concept.source_code or str(vac_cc.get("text") or "")

        fallback_d = visit_date_by_id.get(v_id, default_start_date) if v_id else default_start_date
        occ_d = _parse_iso_date(imm_res.get("occurrenceDateTime"), fallback=fallback_d.isoformat())
        occ_dt = _parse_iso_datetime(imm_res.get("occurrenceDateTime"), occ_d)

        d_id = len(drug_rows) + 1
        drug_rows.append(
            {
                "drug_exposure_id": d_id,
                "person_id": p_id,
                "drug_concept_id": res_concept.standard_concept_id,
                "drug_exposure_start_date": occ_d,
                "drug_exposure_start_datetime": occ_dt,
                "drug_exposure_end_date": occ_d,
                "drug_exposure_end_datetime": occ_dt,
                "verbatim_end_date": occ_d,
                "drug_type_concept_id": imm_drug_type_id,
                "stop_reason": None,
                "refills": None,
                "quantity": default_drug_quantity,
                "days_supply": default_drug_days_supply,
                "sig": _truncate(f"Vaccination PEV: {source_val}", 255),
                "route_concept_id": 0,
                "lot_number": _truncate(imm_res.get("lotNumber"), 50),
                "provider_id": None,
                "visit_occurrence_id": v_id,
                "visit_detail_id": None,
                "drug_source_value": _truncate(source_val, 100),
                "drug_source_concept_id": res_concept.source_concept_id,
                "route_source_value": None,
                "dose_unit_source_value": None,
            }
        )
        crosswalk.append(
            {
                "omop_table": "drug_exposure",
                "omop_id": d_id,
                "fhir_resource_type": "Immunization",
                "fhir_id": imm_fhir_id,
            }
        )

        if trace_imm_proc:
            pr_id = len(procedure_rows) + 1
            procedure_rows.append(
                {
                    "procedure_occurrence_id": pr_id,
                    "person_id": p_id,
                    "procedure_concept_id": 0,
                    "procedure_date": occ_d,
                    "procedure_datetime": occ_dt,
                    "procedure_end_date": occ_d,
                    "procedure_end_datetime": occ_dt,
                    "procedure_type_concept_id": imm_drug_type_id,
                    "modifier_concept_id": default_modifier_concept_id,
                    "quantity": default_procedure_quantity,
                    "provider_id": None,
                    "visit_occurrence_id": v_id,
                    "visit_detail_id": None,
                    "procedure_source_value": _truncate(f"PEV_ADMIN:{source_val}", 100),
                    "procedure_source_concept_id": default_procedure_source_concept_id,
                    "modifier_source_value": None,
                }
            )
            crosswalk.append(
                {
                    "omop_table": "procedure_occurrence",
                    "omop_id": pr_id,
                    "fhir_resource_type": "Immunization",
                    "fhir_id": imm_fhir_id,
                }
            )

    # ------------------------------------------------------------------
    # 7. PROCEDURE_OCCURRENCE (depuis TogoProcedure)
    # ------------------------------------------------------------------
    for proc_res in clinical.get("Procedure", []):
        proc_fhir_id = str(proc_res["id"])
        p_id = person_id_by_fhir.get(_extract_id(proc_res.get("subject")))
        if p_id is None:
            continue
        v_id = visit_id_by_fhir.get(_extract_id(proc_res.get("encounter")))

        codings = (
            proc_res.get("code", {}).get("coding", [])
            if isinstance(proc_res.get("code"), dict)
            else []
        )
        res_concept = vocab.resolve_codings(
            codings, preferred_vocabs=("SNOMED", "ICD10"), fallback_domain="Procedure"
        )
        source_val = res_concept.source_code or str(proc_res.get("code", {}).get("text") or "")

        fallback_d = visit_date_by_id.get(v_id, default_start_date) if v_id else default_start_date
        perf_d = _parse_iso_date(proc_res.get("performedDateTime"), fallback=fallback_d.isoformat())
        perf_dt = _parse_iso_datetime(proc_res.get("performedDateTime"), perf_d)

        pr_id = len(procedure_rows) + 1
        procedure_rows.append(
            {
                "procedure_occurrence_id": pr_id,
                "person_id": p_id,
                "procedure_concept_id": res_concept.standard_concept_id,
                "procedure_date": perf_d,
                "procedure_datetime": perf_dt,
                "procedure_end_date": perf_d,
                "procedure_end_datetime": perf_dt,
                "procedure_type_concept_id": ehr_type_id,
                "modifier_concept_id": default_modifier_concept_id,
                "quantity": default_procedure_quantity,
                "provider_id": None,
                "visit_occurrence_id": v_id,
                "visit_detail_id": None,
                "procedure_source_value": _truncate(source_val, 100),
                "procedure_source_concept_id": res_concept.source_concept_id,
                "modifier_source_value": None,
            }
        )
        crosswalk.append(
            {
                "omop_table": "procedure_occurrence",
                "omop_id": pr_id,
                "fhir_resource_type": "Procedure",
                "fhir_id": proc_fhir_id,
            }
        )

    # ------------------------------------------------------------------
    # 7 bis. OBSERVATION_PERIOD (couvrant 100 % des événements cliniques,
    #        y compris les vaccinations PEV - correctif DQD-PLAU-004 Étape 16)
    # ------------------------------------------------------------------
    person_all_dates: dict[int, list[dt.date]] = defaultdict(list)
    for pid, dlist in person_visit_dates.items():
        person_all_dates[pid].extend(dlist)
    for crow in condition_rows:
        person_all_dates[crow["person_id"]].append(crow["condition_start_date"])
        if crow["condition_end_date"] is not None:
            person_all_dates[crow["person_id"]].append(crow["condition_end_date"])
    for mrow in measurement_rows:
        person_all_dates[mrow["person_id"]].append(mrow["measurement_date"])
    for orow in observation_rows:
        person_all_dates[orow["person_id"]].append(orow["observation_date"])
    for drow in drug_rows:
        person_all_dates[drow["person_id"]].append(drow["drug_exposure_start_date"])
        if drow["drug_exposure_end_date"] is not None:
            person_all_dates[drow["person_id"]].append(drow["drug_exposure_end_date"])
    for prrow in procedure_rows:
        person_all_dates[prrow["person_id"]].append(prrow["procedure_date"])
        if prrow["procedure_end_date"] is not None:
            person_all_dates[prrow["person_id"]].append(prrow["procedure_end_date"])

    obs_period_rows: list[dict[str, Any]] = []
    for prow in person_rows:
        p_id = prow["person_id"]
        dates = person_all_dates.get(p_id)
        if dates:
            p_start = min(dates)
            p_end = max(dates)
        else:
            p_start = default_start_date
            p_end = default_end_date
        obs_period_rows.append(
            {
                "observation_period_id": p_id,
                "person_id": p_id,
                "observation_period_start_date": p_start,
                "observation_period_end_date": p_end,
                "period_type_concept_id": period_type_id,
            }
        )

    # ------------------------------------------------------------------
    # 8. CDM_SOURCE (requis par Achilles / DQD Étape 16)
    # ------------------------------------------------------------------
    meta = config.cdm_metadata
    cdm_source_rows = [
        {
            "cdm_source_name": meta.cdm_source_name,
            "cdm_source_abbreviation": meta.cdm_source_abbreviation,
            "cdm_holder": meta.cdm_holder,
            "source_description": meta.source_description,
            "source_documentation_reference": "https://github.com/togo-fhir-pipeline",
            "cdm_etl_reference": f"fhir-pipeline-omop-etl-v{config.version}",
            "source_release_date": dt.date.fromisoformat(meta.source_release_date),
            "cdm_release_date": dt.date.fromisoformat(meta.cdm_release_date),
            "cdm_version": meta.cdm_version,
            "cdm_version_concept_id": meta.cdm_version_concept_id,
            "vocabulary_version": meta.vocabulary_version,
        }
    ]

    # ------------------------------------------------------------------
    # 9. Règle d'étanchéité INV-04 : MeasureReport isolés dans gold_dhis2_indicators
    # ------------------------------------------------------------------
    dhis2_rows: list[dict[str, Any]] = []
    for mr in measure_reports:
        mr_id = str(mr.get("id") or "")
        org_ref_id = _extract_id(mr.get("subject"))
        dist_code = org_id_to_district.get(org_ref_id, org_ref_id)
        period = mr.get("period") if isinstance(mr.get("period"), dict) else {}
        p_start = str(period.get("start") or "")[:10]
        p_end = str(period.get("end") or "")[:10]
        dhis2_period = p_start[:7].replace("-", "") if len(p_start) >= 7 else ""

        for grp in mr.get("group", []):
            codings = (
                grp.get("code", {}).get("coding", []) if isinstance(grp.get("code"), dict) else []
            )
            de_id = str(codings[0].get("code") or "") if codings else ""
            de_name = str(grp.get("code", {}).get("text") or de_id)
            pop_list = grp.get("population", [])
            if pop_list and isinstance(pop_list[0], dict) and "count" in pop_list[0]:
                val = int(pop_list[0]["count"])
            else:
                val = int(round(float(grp.get("measureScore", {}).get("value", 0))))
            dhis2_rows.append(
                {
                    "measure_report_fhir_id": mr_id,
                    "district_code": dist_code,
                    "period": dhis2_period,
                    "period_start": p_start,
                    "period_end": p_end,
                    "data_element_id": de_id,
                    "data_element_name": de_name,
                    "value": val,
                }
            )
    dhis2_rows.sort(key=lambda r: (r["period"], r["district_code"], r["data_element_id"]))

    expected_fhir_counts: dict[str, int] = {
        "care_site": len(clinical.get("Location", [])),
        "person": len(clinical.get("Patient", [])),
        "observation_period": len(clinical.get("Patient", [])),
        "visit_occurrence": len(clinical.get("Encounter", [])),
        "condition_occurrence": len(clinical.get("Condition", [])),
        "measurement_plus_observation": expected_measurement_or_obs,
        "drug_exposure": len(clinical.get("MedicationRequest", []))
        + len(clinical.get("Immunization", [])),
        "procedure_occurrence": len(clinical.get("Procedure", []))
        + (len(clinical.get("Immunization", [])) if trace_imm_proc else 0),
    }

    tables: dict[str, list[dict[str, Any]]] = {
        "location": location_rows,
        "care_site": care_site_rows,
        "cdm_source": cdm_source_rows,
        "person": person_rows,
        "observation_period": obs_period_rows,
        "visit_occurrence": visit_rows,
        "condition_occurrence": condition_rows,
        "measurement": measurement_rows,
        "observation": observation_rows,
        "drug_exposure": drug_rows,
        "procedure_occurrence": procedure_rows,
    }

    return OmopTransformedDataset(
        tables=tables,
        dhis2_indicators=dhis2_rows,
        crosswalk=crosswalk,
        expected_fhir_counts=expected_fhir_counts,
    )
