"""Mapper canonique -> FHIR R4 TogoPatient avec consolidation MPI sans perte d'identifiants."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from src.fhir_transform.ids import (
    ReferenceIndex,
    build_traceability_meta,
    deterministic_fhir_id,
    extract_traceability,
    format_iso_date,
    namespace_from_url,
)
from src.fhir_transform.schemas import (
    FhirMappingConfig,
    FhirQuarantineRecord,
    MappedResourceRecord,
)
from src.terminology.uris import (
    URI_CS_AGE_PRECISION,
    URI_CS_HEALTH_DISTRICT,
    URI_EXT_DISTRICT_REF,
    URI_EXT_ESTIMATED_AGE,
    URI_PATIENT_LOCAL,
    URI_PATIENT_MPI,
    URI_PATIENT_NNI,
    URI_PROFILE_PATIENT,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

VALID_GENDERS: frozenset[str] = frozenset({"male", "female", "other", "unknown"})


def _append_unique_identifier(
    identifiers: list[dict[str, str]],
    seen: set[tuple[str, str]],
    system: str,
    value: str | None,
) -> None:
    """Ajoute un identifiant FHIR sans doublon dans la liste cible."""
    if not value:
        return
    pair = (system, value)
    if pair not in seen:
        seen.add(pair)
        identifiers.append({"system": system, "value": value})


def _non_empty_str(value: Any) -> str | None:
    """Retourne une chaîne nettoyée ou None si absente/NaN."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat"}:
        return None
    return text


def map_patients(
    patient_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord], dict[str, str]]:
    """Consolide les lignes canoniques `patients.parquet` par `mpi_id` vers `TogoPatient`.

    Préserve tous les identifiants sources fusionnés (`identifier[mpi]`, tous les
    `identifier[local]` IPP et `identifier[nni]`) et enregistre chaque `patient_id`
    source comme alias dans `ReferenceIndex` afin de garantir zéro référence brisée.

    Args:
        patient_rows: Lignes canoniques de `patients.parquet`.
        ref_index: Index centralisé des références FHIR.
        config: Configuration déclarative YAML.

    Returns:
        Tuple `(enregistrements_mappes, rejets_quarantaine, index_genre_par_ref_et_cle)`.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []
    patient_genders: dict[str, str] = {}

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in patient_rows:
        mpi_id = _non_empty_str(row.get("mpi_id"))
        pat_id = _non_empty_str(row.get("patient_id"))
        key = mpi_id or pat_id
        if not key:
            trace = extract_traceability(row, fallback_id="missing-patient-id")
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Patient",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_PAT_MISSING_ID",
                    error_message="Aucun mpi_id ni patient_id présent pour TogoPatient.",
                    raw_payload_json=str(row),
                )
            )
            continue
        grouped[key].append(row)

    for group_key in sorted(grouped):
        cluster_rows = sorted(
            grouped[group_key],
            key=lambda r: (str(r.get("patient_id") or ""), int(r.get("source_row") or 0)),
        )
        primary = cluster_rows[0]
        trace = extract_traceability(primary, fallback_id=group_key)

        genders = {
            g for r in cluster_rows if (g := _non_empty_str(r.get("gender"))) in VALID_GENDERS
        }
        if not genders:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Patient",
                    source_id=group_key,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_PAT_INVALID_GENDER",
                    error_message="Genre administratif manquant ou invalide pour TogoPatient.",
                    raw_payload_json=str(primary),
                )
            )
            continue
        if len(genders) > 1:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Patient",
                    source_id=group_key,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_INV02_GENDER_CONFLICT",
                    error_message=f"Conflit de sexe biologique dans le cluster MPI {group_key} : {sorted(genders)}.",
                    raw_payload_json=str(primary),
                )
            )
            continue

        gender = next(iter(genders))
        fhir_id = deterministic_fhir_id("Patient", group_key, namespace=ns)

        # Consolidation sans perte de tous les identifiants du cluster MPI
        identifiers: list[dict[str, str]] = []
        seen_ident: set[tuple[str, str]] = set()

        mpi_val = _non_empty_str(primary.get("mpi_id"))
        if mpi_val:
            _append_unique_identifier(identifiers, seen_ident, URI_PATIENT_MPI, mpi_val)

        aliases: list[str] = []
        for r in cluster_rows:
            pid = _non_empty_str(r.get("patient_id"))
            if pid:
                aliases.append(pid)
                _append_unique_identifier(identifiers, seen_ident, URI_PATIENT_LOCAL, pid)
            ident_val = _non_empty_str(r.get("identifier_value"))
            if ident_val:
                _append_unique_identifier(identifiers, seen_ident, URI_PATIENT_LOCAL, ident_val)
            nni_val = _non_empty_str(r.get("nni"))
            if nni_val:
                _append_unique_identifier(identifiers, seen_ident, URI_PATIENT_NNI, nni_val)

        patient_res: dict[str, Any] = {
            "resourceType": "Patient",
            "id": fhir_id,
            "meta": build_traceability_meta(URI_PROFILE_PATIENT, trace, config.traceability_system),
            "identifier": identifiers,
            "gender": gender,
        }

        family = _non_empty_str(primary.get("family_name"))
        given = _non_empty_str(primary.get("given_name"))
        if family or given:
            name_obj: dict[str, Any] = {"use": "official"}
            if family:
                name_obj["family"] = family
            if given:
                name_obj["given"] = [given]
            patient_res["name"] = [name_obj]

        birth_date = format_iso_date(primary.get("birth_date"))
        if birth_date:
            patient_res["birthDate"] = birth_date

        # Extension précision d'âge estimé (VAL-003) pilotée par la configuration YAML
        raw_prec = (_non_empty_str(primary.get("age_precision")) or "exact").lower()
        prec_map = config.age_precision_mapping.get(raw_prec)
        if prec_map is None:
            is_est = bool(
                primary.get("is_estimated_birth_date") or primary.get("estimated_age_flag")
            )
            fallback_key = "approximate-year" if is_est else "exact"
            prec_map = config.age_precision_mapping[fallback_key]

        patient_res["extension"] = [
            {
                "url": URI_EXT_ESTIMATED_AGE,
                "valueCodeableConcept": {
                    "coding": [
                        {
                            "system": URI_CS_AGE_PRECISION,
                            "code": prec_map.code,
                            "display": prec_map.display,
                        }
                    ]
                },
            }
        ]

        phone = _non_empty_str(primary.get("phone_number"))
        if phone:
            patient_res["telecom"] = [{"system": "phone", "value": phone, "use": "mobile"}]

        district = _non_empty_str(primary.get("address_district_code")) or _non_empty_str(
            primary.get("residence_district_code")
        )
        region = _non_empty_str(primary.get("address_region_code")) or _non_empty_str(
            primary.get("residence_region_code")
        )
        city = _non_empty_str(primary.get("address_city"))
        country = _non_empty_str(primary.get("country_code")) or "TG"
        if district or region or city:
            addr_obj: dict[str, Any] = {"country": country}
            if city:
                addr_obj["city"] = city
            if district:
                addr_obj["district"] = district
                addr_obj["extension"] = [
                    {
                        "url": URI_EXT_DISTRICT_REF,
                        "valueCoding": {
                            "system": URI_CS_HEALTH_DISTRICT,
                            "code": district,
                        },
                    }
                ]
            if region:
                addr_obj["state"] = region
            patient_res["address"] = [addr_obj]

        pat_ref = ref_index.register("Patient", group_key, fhir_id, aliases=aliases)
        patient_genders[pat_ref] = gender
        patient_genders[group_key] = gender
        for alias in aliases:
            patient_genders[alias] = gender

        records.append(
            MappedResourceRecord(
                resource_type="Patient",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_PATIENT,
                resource=patient_res,
                traceability=trace,
                source_entity="patients",
                hierarchy_depth=0,
            )
        )

    return records, quarantine, patient_genders
