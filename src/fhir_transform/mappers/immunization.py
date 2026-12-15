"""Mapper canonique -> FHIR R4 TogoImmunization (vaccinations du PEV Togo)."""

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
    URI_CS_PEV_VACCINES,
    URI_PROFILE_IMMUNIZATION,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _non_empty(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return None if (not s or s.lower() in {"nan", "none", "nat"}) else s


def map_immunizations(
    immunization_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les vaccinations canoniques `immunizations.parquet` en `TogoImmunization`.

    Vérifie l'invariant `inv-imm-dose` (numéro de dose dans `[1..5]`) et résout les
    références `patient`, `encounter` et `location`.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []

    sorted_rows = sorted(immunization_rows, key=lambda r: str(r.get("immunization_id") or ""))

    for row in sorted_rows:
        imm_id = _non_empty(row.get("immunization_id"))
        trace = extract_traceability(row, fallback_id=imm_id or "missing-immunization-id")

        if not imm_id:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Immunization",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_IMM_MISSING_ID",
                    error_message="immunization_id manquant pour TogoImmunization.",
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
                    entity_type="Immunization",
                    source_id=imm_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_PATIENT_REF",
                    error_message=f"Patient introuvable pour Immunization {imm_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        enc_raw = _non_empty(row.get("encounter_id"))
        enc_ref = ref_index.resolve("Encounter", enc_raw) if enc_raw else None
        if enc_raw and not enc_ref:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Immunization",
                    source_id=imm_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_ENCOUNTER_REF",
                    error_message=f"Encounter '{enc_raw}' introuvable pour Immunization {imm_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        vaccine_code = _non_empty(row.get("vaccine_code"))
        vaccine_display = _non_empty(row.get("vaccine_display") or row.get("vaccine_name"))
        if not vaccine_code:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Immunization",
                    source_id=imm_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_IMM_MISSING_VACCINE",
                    error_message=f"vaccine_code manquant pour Immunization {imm_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        occ_dt = format_iso_datetime(
            row.get("occurrence_date")
            or row.get("administered_date")
            or row.get("administration_date")
        )
        if not occ_dt:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Immunization",
                    source_id=imm_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_IMM_MISSING_DATE",
                    error_message=f"Date d'administration manquante pour Immunization {imm_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        dose_raw = row.get("dose_number")
        dose_int: int | None = None
        if dose_raw is not None:
            try:
                dose_int = int(dose_raw)
            except (TypeError, ValueError):
                dose_int = -1
            if dose_int < 1 or dose_int > 5:
                quarantine.append(
                    FhirQuarantineRecord(
                        entity_type="Immunization",
                        source_id=imm_id,
                        source_file=trace.source_file,
                        source_row=trace.source_row,
                        content_hash=trace.content_hash,
                        error_code="FHIR_MAP_INV_IMM_DOSE",
                        error_message=f"Violation inv-imm-dose : dose ({dose_raw}) hors [1..5].",
                        raw_payload_json=str(row),
                    )
                )
                continue

        fhir_id = deterministic_fhir_id("Immunization", imm_id, namespace=ns)
        vac_coding: dict[str, str] = {"system": URI_CS_PEV_VACCINES, "code": vaccine_code}
        if vaccine_display:
            vac_coding["display"] = vaccine_display

        imm_res: dict[str, Any] = {
            "resourceType": "Immunization",
            "id": fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_IMMUNIZATION, trace, config.traceability_system
            ),
            "status": _non_empty(row.get("status")) or "completed",
            "vaccineCode": {
                "coding": [vac_coding],
                "text": vaccine_display or vaccine_code,
            },
            "patient": {"reference": patient_ref},
            "occurrenceDateTime": occ_dt,
        }
        if enc_ref:
            imm_res["encounter"] = {"reference": enc_ref}

        lot = _non_empty(row.get("lot_number"))
        if lot:
            imm_res["lotNumber"] = lot

        loc_ref = ref_index.resolve("Location", row.get("facility_id"))
        if loc_ref:
            imm_res["location"] = {"reference": loc_ref}

        if dose_int is not None:
            imm_res["protocolApplied"] = [
                {
                    "doseNumberPositiveInt": dose_int,
                    "series": "Calendrier Vaccinal PEV Togo",
                }
            ]

        ref_index.register("Immunization", imm_id, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="Immunization",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_IMMUNIZATION,
                resource=imm_res,
                traceability=trace,
                source_entity="immunizations",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
