"""Mapper canonique -> FHIR R4 TogoEncounter (consultations et séjours hospitaliers)."""

from __future__ import annotations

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
)
from src.terminology.uris import (
    URI_ENCOUNTER,
    URI_ICD10,
    URI_PROFILE_ENCOUNTER,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def map_encounters(
    encounter_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les lignes canoniques `encounters.parquet` en ressources `TogoEncounter`.

    Args:
        encounter_rows: Lignes canoniques de consultations/hospitalisations.
        ref_index: Index centralisé (doit contenir `Patient`, `Organization`, `Location`).
        config: Configuration déclarative YAML.

    Returns:
        Tuple `(enregistrements_mappes, rejets_quarantaine)`.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []

    sorted_rows = sorted(encounter_rows, key=lambda r: str(r.get("encounter_id") or ""))

    for row in sorted_rows:
        enc_id = str(row.get("encounter_id") or "").strip()
        trace = extract_traceability(row, fallback_id=enc_id or "missing-encounter-id")

        if not enc_id:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Encounter",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_ENC_MISSING_ID",
                    error_message="encounter_id manquant pour TogoEncounter.",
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
                    entity_type="Encounter",
                    source_id=enc_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_PATIENT_REF",
                    error_message=f"Patient introuvable dans ReferenceIndex pour Encounter {enc_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        start_dt = format_iso_datetime(
            row.get("period_start") or row.get("start_datetime") or row.get("start_date")
        )
        end_dt = format_iso_datetime(
            row.get("period_end") or row.get("end_datetime") or row.get("end_date")
        )
        if start_dt and end_dt and start_dt > end_dt:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Encounter",
                    source_id=enc_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_ENC_CHRONO_INVERSION",
                    error_message=f"Inversion chronologique Encounter ({start_dt} > {end_dt}).",
                    raw_payload_json=str(row),
                )
            )
            continue

        fhir_id = deterministic_fhir_id("Encounter", enc_id, namespace=ns)
        raw_class = str(row.get("encounter_class") or "ambulatory").strip().lower()
        class_map = config.encounter_class_mapping.get(raw_class)
        act_code = class_map.code if class_map else "AMB"
        act_display = class_map.display if class_map else "Ambulatoire"

        enc_res: dict[str, Any] = {
            "resourceType": "Encounter",
            "id": fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_ENCOUNTER, trace, config.traceability_system
            ),
            "identifier": [{"system": URI_ENCOUNTER, "value": enc_id}],
            "status": str(row.get("status") or "finished"),
            "class": {
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": act_code,
                "display": act_display,
            },
            "subject": {"reference": patient_ref},
        }

        if start_dt or end_dt:
            period: dict[str, str] = {}
            if start_dt:
                period["start"] = start_dt
            if end_dt:
                period["end"] = end_dt
            enc_res["period"] = period

        org_ref = ref_index.resolve("Organization", row.get("facility_id")) or ref_index.resolve(
            "Organization", row.get("facility_code")
        )
        if org_ref:
            enc_res["serviceProvider"] = {"reference": org_ref}

        loc_ref = ref_index.resolve("Location", row.get("facility_id")) or ref_index.resolve(
            "Location", row.get("facility_code")
        )
        if loc_ref:
            enc_res["location"] = [{"location": {"reference": loc_ref}, "status": "completed"}]

        reason_code = str(row.get("reason_code") or "").strip()
        reason_display = str(row.get("reason_display") or "").strip()
        if reason_code or reason_display:
            reason_entry: dict[str, Any] = {}
            if reason_code:
                coding: dict[str, str] = {"system": URI_ICD10, "code": reason_code}
                if reason_display:
                    coding["display"] = reason_display
                reason_entry["coding"] = [coding]
            if reason_display:
                reason_entry["text"] = reason_display
            enc_res["reasonCode"] = [reason_entry]

        ref_index.register("Encounter", enc_id, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="Encounter",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_ENCOUNTER,
                resource=enc_res,
                traceability=trace,
                source_entity="encounters",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
