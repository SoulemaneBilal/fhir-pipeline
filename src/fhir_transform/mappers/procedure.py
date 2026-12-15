"""Mapper canonique -> FHIR R4 TogoProcedure (actes obstétricaux SMI sous veto INV-02)."""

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
    URI_ICD10,
    URI_PROFILE_PROCEDURE,
    URI_SNOMED_CT,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _non_empty(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return None if (not s or s.lower() in {"nan", "none", "nat"}) else s


def map_procedures(
    pregnancy_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
    patient_genders: dict[str, str] | None = None,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les accouchements (`is_delivery == True`) de `pregnancy.parquet` en `TogoProcedure`.

    Applique strictement l'invariant biologique `INV-02` (veto absolu sur patient masculin).
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []
    genders = patient_genders or {}

    sorted_rows = sorted(pregnancy_rows, key=lambda r: str(r.get("pregnancy_id") or ""))

    for row in sorted_rows:
        if not bool(row.get("is_delivery")):
            continue

        preg_id = _non_empty(row.get("pregnancy_id"))
        trace = extract_traceability(row, fallback_id=preg_id or "missing-procedure-id")
        if not preg_id:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Procedure",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_PROC_MISSING_ID",
                    error_message="pregnancy_id manquant pour TogoProcedure.",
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
                    entity_type="Procedure",
                    source_id=preg_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_PATIENT_REF",
                    error_message=f"Patient introuvable pour Procedure {preg_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        # Invariant biologique INV-02
        pat_gender = genders.get(patient_ref) or _non_empty(row.get("patient_gender"))
        if pat_gender != "female":
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Procedure",
                    source_id=preg_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_INV02_OBSTETRIC_NON_FEMALE",
                    error_message=(
                        f"Violation INV-02 : acte obstétrical rejeté pour patient de sexe '{pat_gender}'."
                    ),
                    raw_payload_json=str(row),
                )
            )
            continue

        enc_raw = _non_empty(row.get("encounter_id"))
        enc_ref = ref_index.resolve("Encounter", enc_raw) if enc_raw else None
        if enc_raw and not enc_ref:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Procedure",
                    source_id=preg_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_ENCOUNTER_REF",
                    error_message=f"Encounter '{enc_raw}' introuvable pour Procedure {preg_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        codings: list[dict[str, str]] = []
        snomed = _non_empty(row.get("snomed_code"))
        snomed_display = _non_empty(row.get("snomed_display"))
        icd10 = _non_empty(row.get("icd10_code"))
        icd10_display = _non_empty(row.get("icd10_display"))
        if snomed:
            c: dict[str, str] = {"system": URI_SNOMED_CT, "code": snomed}
            if snomed_display:
                c["display"] = snomed_display
            codings.append(c)
        if icd10:
            c2: dict[str, str] = {"system": URI_ICD10, "code": icd10}
            if icd10_display:
                c2["display"] = icd10_display
            codings.append(c2)

        if not codings:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Procedure",
                    source_id=preg_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_PROC_MISSING_CODE",
                    error_message=f"Aucun code SNOMED/CIM-10 disponible pour Procedure {preg_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        fhir_id = deterministic_fhir_id("Procedure", preg_id, namespace=ns)
        proc_res: dict[str, Any] = {
            "resourceType": "Procedure",
            "id": fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_PROCEDURE, trace, config.traceability_system
            ),
            "status": "completed",
            "code": {
                "coding": codings,
                "text": icd10_display or snomed_display or "Acte obstétrical",
            },
            "subject": {"reference": patient_ref},
        }
        if enc_ref:
            proc_res["encounter"] = {"reference": enc_ref}

        performed = format_iso_datetime(row.get("recorded_date"))
        if performed:
            proc_res["performedDateTime"] = performed

        loc_ref = ref_index.resolve("Location", row.get("facility_id"))
        if loc_ref:
            proc_res["location"] = {"reference": loc_ref}

        org_ref = ref_index.resolve("Organization", row.get("facility_id"))
        if org_ref:
            proc_res["performer"] = [{"actor": {"reference": org_ref}}]

        ref_index.register("Procedure", preg_id, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="Procedure",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_PROCEDURE,
                resource=proc_res,
                traceability=trace,
                source_entity="pregnancy",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
