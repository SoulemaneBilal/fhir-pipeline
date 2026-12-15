"""Mapper canonique -> FHIR R4 TogoObservation (numérique UCUM, codée, et composée PAS+PAD)."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from src.fhir_transform.ids import (
    ReferenceIndex,
    build_traceability_meta,
    deterministic_fhir_id,
    extract_traceability,
    format_iso_datetime,
    namespace_from_url,
)
from src.fhir_transform.schemas import (
    FhirMappingConfig,
    FhirQuarantineRecord,
    MappedResourceRecord,
    TraceabilityMeta,
)
from src.terminology.uris import (
    URI_LOINC,
    URI_PROFILE_OBSERVATION,
    URI_UCUM,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _non_empty(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return None if (not s or s.lower() in {"nan", "none", "nat"}) else s


def _parse_numeric(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _build_category(raw_category: str | None, config: FhirMappingConfig) -> list[dict[str, Any]]:
    key = (raw_category or "exam").strip().lower()
    mapped = config.observation_category_mapping.get(key)
    code = mapped.code if mapped else "exam"
    display = mapped.display if mapped else "Examen clinique"
    return [
        {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                    "code": code,
                    "display": display,
                }
            ]
        }
    ]


def map_observations(
    observation_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme `observations.parquet` en ressources `TogoObservation` (3 modalités).

    Gère :
    1. **Observations composées** (ex. panel Tension Artérielle `LOINC 85354-9` assemblant
       PAS `8480-6` + PAD `8462-4` d'une même consultation en `Observation.component`) ;
    2. **Observations numériques** (`valueQuantity` avec unité UCUM stricte) ;
    3. **Observations qualitatives codées** (`valueCodeableConcept` via le catalogue
       déclaratif `qualitative_value_mappings`, ou `valueString` si libellé non catalogué).

    Les composantes orphelines (ex. PAS seule sans PAD correspondante) sont automatiquement
    mappées en observations numériques unitaires afin qu'aucune donnée ne soit perdue.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []

    sorted_rows = sorted(observation_rows, key=lambda r: str(r.get("observation_id") or ""))

    # Étape A : détection des paires composées (selon les règles déclaratives YAML)
    consumed_obs_ids: set[str] = set()
    for rule_name in sorted(config.composite_observations):
        rule = config.composite_observations[rule_name]
        if not rule.enabled or len(rule.component_loinc_codes) < 2:
            continue
        target_codes = set(rule.component_loinc_codes)
        grouped_candidates: dict[tuple[str, ...], dict[str, dict[str, Any]]] = defaultdict(dict)

        for row in sorted_rows:
            obs_id = _non_empty(row.get("observation_id"))
            loinc = _non_empty(row.get("loinc_code"))
            if not obs_id or obs_id in consumed_obs_ids or loinc not in target_codes:
                continue
            group_vals = tuple(_non_empty(row.get(col)) or "" for col in rule.group_by)
            if not all(group_vals):
                continue
            # Conserver la première occurrence déterministe par code LOINC dans le groupe
            if loinc not in grouped_candidates[group_vals]:
                grouped_candidates[group_vals][loinc] = row

        for group_key in sorted(grouped_candidates):
            parts = grouped_candidates[group_key]
            if not target_codes.issubset(parts.keys()):
                continue

            ordered_parts = [parts[code] for code in rule.component_loinc_codes]
            first_row = ordered_parts[0]
            patient_ref = ref_index.resolve(
                "Patient", first_row.get("mpi_id")
            ) or ref_index.resolve("Patient", first_row.get("patient_id"))
            enc_raw = _non_empty(first_row.get("encounter_id"))
            enc_ref = ref_index.resolve("Encounter", enc_raw) if enc_raw else None
            if not patient_ref or (enc_raw and not enc_ref):
                continue

            components: list[dict[str, Any]] = []
            valid_panel = True
            for part_row in ordered_parts:
                loinc_code = _non_empty(part_row.get("loinc_code"))
                loinc_display = _non_empty(part_row.get("loinc_display"))
                num_val = _parse_numeric(
                    part_row.get("value_quantity")
                    if part_row.get("value_quantity") is not None
                    else part_row.get("value_numeric")
                )
                unit = _non_empty(part_row.get("value_unit") or part_row.get("unit"))
                if not loinc_code or num_val is None or not unit:
                    valid_panel = False
                    break
                comp_coding: dict[str, str] = {"system": URI_LOINC, "code": loinc_code}
                if loinc_display:
                    comp_coding["display"] = loinc_display
                components.append(
                    {
                        "code": {"coding": [comp_coding], "text": loinc_display or loinc_code},
                        "valueQuantity": {
                            "value": num_val,
                            "unit": unit,
                            "system": URI_UCUM,
                            "code": unit,
                        },
                    }
                )

            if not valid_panel:
                continue

            panel_source_ids = [str(r["observation_id"]) for r in ordered_parts]
            panel_key = f"{rule.panel_loinc}:{'|'.join(group_key)}"
            panel_fhir_id = deterministic_fhir_id("Observation", panel_key, namespace=ns)
            first_trace = extract_traceability(first_row, fallback_id=panel_key)
            combined_hash = hashlib.sha256(
                "|".join(
                    extract_traceability(r, fallback_id=str(r["observation_id"])).content_hash
                    for r in ordered_parts
                ).encode("utf-8")
            ).hexdigest()
            panel_trace = TraceabilityMeta(
                source_file=first_trace.source_file,
                source_row=first_trace.source_row,
                source_id="+".join(panel_source_ids),
                ingested_at=first_trace.ingested_at,
                content_hash=combined_hash,
            )

            panel_res: dict[str, Any] = {
                "resourceType": "Observation",
                "id": panel_fhir_id,
                "meta": build_traceability_meta(
                    URI_PROFILE_OBSERVATION, panel_trace, config.traceability_system
                ),
                "status": "final",
                "category": _build_category(rule.category, config),
                "code": {
                    "coding": [
                        {
                            "system": URI_LOINC,
                            "code": rule.panel_loinc,
                            "display": rule.panel_display,
                        }
                    ],
                    "text": rule.panel_display,
                },
                "subject": {"reference": patient_ref},
                "component": components,
            }
            if enc_ref:
                panel_res["encounter"] = {"reference": enc_ref}
            eff_dt = format_iso_datetime(
                first_row.get("effective_datetime")
                or first_row.get("observation_datetime")
                or first_row.get("effective_date")
            )
            if eff_dt:
                panel_res["effectiveDateTime"] = eff_dt

            ref_index.register("Observation", panel_key, panel_fhir_id, aliases=panel_source_ids)
            consumed_obs_ids.update(panel_source_ids)
            records.append(
                MappedResourceRecord(
                    resource_type="Observation",
                    fhir_id=panel_fhir_id,
                    profile_url=URI_PROFILE_OBSERVATION,
                    resource=panel_res,
                    traceability=panel_trace,
                    source_entity="observations_composite",
                    hierarchy_depth=0,
                )
            )

    # Étape B : observations individuelles (numériques UCUM ou qualitatives codées)
    for row in sorted_rows:
        obs_id = _non_empty(row.get("observation_id"))
        if obs_id and obs_id in consumed_obs_ids:
            continue

        trace = extract_traceability(row, fallback_id=obs_id or "missing-observation-id")
        if not obs_id:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Observation",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_OBS_MISSING_ID",
                    error_message="observation_id manquant pour TogoObservation.",
                    raw_payload_json=str(row),
                )
            )
            continue

        patient_ref = ref_index.resolve("Patient", row.get("mpi_id")) or ref_index.resolve(
            "Patient", row.get("patient_id")
        )
        if not patient_ref:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Observation",
                    source_id=obs_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_PATIENT_REF",
                    error_message=f"Patient introuvable pour Observation {obs_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        enc_raw = _non_empty(row.get("encounter_id"))
        enc_ref = ref_index.resolve("Encounter", enc_raw) if enc_raw else None
        if enc_raw and not enc_ref:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Observation",
                    source_id=obs_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_ENCOUNTER_REF",
                    error_message=f"Encounter '{enc_raw}' introuvable pour Observation {obs_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        loinc_code = _non_empty(row.get("loinc_code"))
        loinc_display = _non_empty(row.get("loinc_display"))
        if not loinc_code:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Observation",
                    source_id=obs_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_OBS_MISSING_CODE",
                    error_message=f"Code LOINC manquant pour Observation {obs_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        num_val = _parse_numeric(
            row.get("value_quantity")
            if row.get("value_quantity") is not None
            else row.get("value_numeric")
        )
        unit = _non_empty(row.get("value_unit") or row.get("unit"))
        str_val = _non_empty(row.get("value_string"))

        if num_val is None and str_val is None:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Observation",
                    source_id=obs_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_OBS_MISSING_VALUE",
                    error_message=f"Aucune valeur numérique ni qualitative pour Observation {obs_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        if num_val is not None and not unit:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Observation",
                    source_id=obs_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_OBS_MISSING_UCUM_UNIT",
                    error_message=f"Unité UCUM manquante pour valeur numérique {num_val} (Observation {obs_id}).",
                    raw_payload_json=str(row),
                )
            )
            continue

        fhir_id = deterministic_fhir_id("Observation", obs_id, namespace=ns)
        loinc_coding: dict[str, str] = {"system": URI_LOINC, "code": loinc_code}
        if loinc_display:
            loinc_coding["display"] = loinc_display

        obs_res: dict[str, Any] = {
            "resourceType": "Observation",
            "id": fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_OBSERVATION, trace, config.traceability_system
            ),
            "status": "final",
            "category": _build_category(_non_empty(row.get("category")), config),
            "code": {"coding": [loinc_coding], "text": loinc_display or loinc_code},
            "subject": {"reference": patient_ref},
        }
        if enc_ref:
            obs_res["encounter"] = {"reference": enc_ref}

        eff_dt = format_iso_datetime(
            row.get("effective_datetime")
            or row.get("observation_datetime")
            or row.get("effective_date")
        )
        if eff_dt:
            obs_res["effectiveDateTime"] = eff_dt

        if num_val is not None and unit:
            obs_res["valueQuantity"] = {
                "value": num_val,
                "unit": unit,
                "system": URI_UCUM,
                "code": unit,
            }
        elif str_val is not None:
            coded_match = config.qualitative_value_mappings.get(str_val.lower())
            if coded_match is not None:
                obs_res["valueCodeableConcept"] = {
                    "coding": [
                        {
                            "system": coded_match.system,
                            "code": coded_match.code,
                            "display": coded_match.display,
                        }
                    ],
                    "text": str_val,
                }
            else:
                obs_res["valueString"] = str_val

        interp = _non_empty(row.get("interpretation"))
        if interp:
            obs_res["interpretation"] = [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
                            "code": interp,
                        }
                    ]
                }
            ]

        ref_index.register("Observation", obs_id, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="Observation",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_OBSERVATION,
                resource=obs_res,
                traceability=trace,
                source_entity="observations",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
