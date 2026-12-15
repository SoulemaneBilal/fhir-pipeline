"""Mapper canonique -> FHIR R4 TogoMedicationRequest (prescriptions ATC OMS)."""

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
    URI_ATC,
    URI_CS_LOCAL_TERMS,
    URI_PROFILE_MEDICATION_REQUEST,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _non_empty(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return None if (not s or s.lower() in {"nan", "none", "nat"}) else s


def map_medications(
    medication_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
    unapproved_terms: set[str] | None = None,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les prescriptions canoniques `medications.parquet` en `TogoMedicationRequest`."""
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []
    review_terms = {t.strip().lower() for t in (unapproved_terms or set())}

    sorted_rows = sorted(
        medication_rows,
        key=lambda r: str(
            r.get("medication_request_id")
            or r.get("prescription_id")
            or r.get("medication_id")
            or ""
        ),
    )

    for row in sorted_rows:
        med_id = _non_empty(
            row.get("medication_request_id")
            or row.get("prescription_id")
            or row.get("medication_id")
        )
        trace = extract_traceability(row, fallback_id=med_id or "missing-medication-id")

        if not med_id:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="MedicationRequest",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_MED_MISSING_ID",
                    error_message="Identifiant de prescription manquant pour TogoMedicationRequest.",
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
                    entity_type="MedicationRequest",
                    source_id=med_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_PATIENT_REF",
                    error_message=f"Patient introuvable pour MedicationRequest {med_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        enc_raw = _non_empty(row.get("encounter_id"))
        enc_ref = ref_index.resolve("Encounter", enc_raw) if enc_raw else None
        if enc_raw and not enc_ref:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="MedicationRequest",
                    source_id=med_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_ENCOUNTER_REF",
                    error_message=f"Encounter '{enc_raw}' introuvable pour MedicationRequest {med_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        atc_code = _non_empty(row.get("atc_code"))
        atc_display = _non_empty(row.get("atc_display"))
        med_name = _non_empty(row.get("medication_name"))
        term_key = (med_name or atc_display or "").strip().lower()
        is_pending = bool(term_key and term_key in review_terms)

        codings: list[dict[str, str]] = []
        if is_pending:
            codings.append(
                {
                    "system": URI_CS_LOCAL_TERMS,
                    "code": "A-REVOIR",
                    "display": med_name or atc_display or "Médicament à revoir",
                }
            )
        elif atc_code:
            coding: dict[str, str] = {"system": URI_ATC, "code": atc_code}
            if atc_display:
                coding["display"] = atc_display
            codings.append(coding)

        if not codings and not med_name:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="MedicationRequest",
                    source_id=med_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_MED_MISSING_CODE",
                    error_message=f"Code ATC et libellé médicament manquants pour {med_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        fhir_id = deterministic_fhir_id("MedicationRequest", med_id, namespace=ns)
        med_cc: dict[str, Any] = {"text": med_name or atc_display or atc_code or "Prescription"}
        if codings:
            med_cc["coding"] = codings

        med_res: dict[str, Any] = {
            "resourceType": "MedicationRequest",
            "id": fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_MEDICATION_REQUEST, trace, config.traceability_system
            ),
            "status": _non_empty(row.get("status")) or "active",
            "intent": "order",
            "medicationCodeableConcept": med_cc,
            "subject": {"reference": patient_ref},
        }
        if enc_ref:
            med_res["encounter"] = {"reference": enc_ref}

        authored = format_iso_datetime(row.get("authored_on") or row.get("prescribed_date"))
        if authored:
            med_res["authoredOn"] = authored

        dosage = _non_empty(row.get("dosage_instruction"))
        if dosage:
            med_res["dosageInstruction"] = [{"text": dosage}]

        ref_index.register("MedicationRequest", med_id, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="MedicationRequest",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_MEDICATION_REQUEST,
                resource=med_res,
                traceability=trace,
                source_entity="medications",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
