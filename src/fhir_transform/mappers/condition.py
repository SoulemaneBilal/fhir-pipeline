"""Mapper canonique -> FHIR R4 TogoCondition (diagnostics CIM-10 / SNOMED / pathologies Togo)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.fhir_transform.ids import (
    ReferenceIndex,
    build_traceability_meta,
    deterministic_fhir_id,
    extract_traceability,
    format_iso_date,
    format_iso_datetime,
    namespace_from_url,
)
from src.fhir_transform.schemas import (
    FhirMappingConfig,
    FhirQuarantineRecord,
    MappedResourceRecord,
)
from src.terminology.uris import (
    URI_CS_LOCAL_TERMS,
    URI_CS_PRIORITY_PATHOLOGY,
    URI_ICD10,
    URI_PROFILE_CONDITION,
    URI_SNOMED_CT,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _non_empty(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return None if (not s or s.lower() in {"nan", "none", "nat"}) else s


def map_conditions(
    condition_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
    patient_genders: dict[str, str] | None = None,
    unapproved_terms: set[str] | None = None,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les diagnostics canoniques `conditions.parquet` en `TogoCondition`.

    Respecte :
    - le double codage CIM-10 / SNOMED CT + pathologie prioritaire togolaise ;
    - le principe inviolable #4 (`AGENT.md` / `VAL-010`) : un libellé dont le statut
      terminologique est `"à revoir"` n'est jamais promu en code standard validé ;
    - l'invariant biologique `INV-02` : rejet en quarantaine de tout diagnostic
      obstétrical/grossesse chez un patient de sexe masculin.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []
    genders = patient_genders or {}
    review_terms = {t.strip().lower() for t in (unapproved_terms or set())}

    sorted_rows = sorted(condition_rows, key=lambda r: str(r.get("condition_id") or ""))

    for row in sorted_rows:
        cond_id = _non_empty(row.get("condition_id"))
        trace = extract_traceability(row, fallback_id=cond_id or "missing-condition-id")

        if not cond_id:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Condition",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_COND_MISSING_ID",
                    error_message="condition_id manquant pour TogoCondition.",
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
                    entity_type="Condition",
                    source_id=cond_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_PATIENT_REF",
                    error_message=f"Patient introuvable dans ReferenceIndex pour Condition {cond_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        enc_raw = _non_empty(row.get("encounter_id"))
        enc_ref = ref_index.resolve("Encounter", enc_raw) if enc_raw else None
        if enc_raw and not enc_ref:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Condition",
                    source_id=cond_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_BROKEN_ENCOUNTER_REF",
                    error_message=f"Encounter '{enc_raw}' introuvable pour Condition {cond_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        icd10 = _non_empty(row.get("icd10_code") or row.get("code"))
        icd10_display = _non_empty(row.get("icd10_display"))
        snomed = _non_empty(row.get("snomed_code"))
        snomed_display = _non_empty(row.get("snomed_display"))
        patho_group = _non_empty(row.get("pathology_group"))
        mapped_patho = (
            config.pathology_group_mapping.get(patho_group.lower()) if patho_group else None
        )

        # Contrôle INV-02 : diagnostic obstétrical / grossesse interdit chez un patient masculin
        pat_gender = genders.get(patient_ref)
        obs_prefixes = tuple(config.obstetrical_rules.icd10_prefixes)
        is_maternal = mapped_patho == "SMI" or (
            icd10 is not None and icd10.startswith(obs_prefixes)
        )
        if pat_gender == "male" and is_maternal:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Condition",
                    source_id=cond_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_INV02_MATERNAL_MALE",
                    error_message=(
                        f"Violation INV-02 : diagnostic obstétrical ({icd10 or mapped_patho}) "
                        f"rejeté pour patient masculin {patient_ref}."
                    ),
                    raw_payload_json=str(row),
                )
            )
            continue

        # Principe #4 : ne jamais promouvoir un libellé en attente de revue humaine ("à revoir")
        term_key = (icd10_display or patho_group or "").strip().lower()
        is_pending_review = bool(term_key and term_key in review_terms)

        codings: list[dict[str, str]] = []
        if is_pending_review:
            codings.append(
                {
                    "system": URI_CS_LOCAL_TERMS,
                    "code": "A-REVOIR",
                    "display": icd10_display or patho_group or "Terme à revoir",
                }
            )
        else:
            if mapped_patho:
                codings.append(
                    {
                        "system": URI_CS_PRIORITY_PATHOLOGY,
                        "code": mapped_patho,
                        "display": patho_group or mapped_patho,
                    }
                )
            if icd10:
                icd_coding: dict[str, str] = {"system": URI_ICD10, "code": icd10}
                if icd10_display:
                    icd_coding["display"] = icd10_display
                codings.append(icd_coding)
            if snomed:
                sct_coding: dict[str, str] = {"system": URI_SNOMED_CT, "code": snomed}
                if snomed_display:
                    sct_coding["display"] = snomed_display
                codings.append(sct_coding)

        if not codings:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Condition",
                    source_id=cond_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_COND_MISSING_CODE",
                    error_message=f"Aucun code clinique disponible pour Condition {cond_id}.",
                    raw_payload_json=str(row),
                )
            )
            continue

        fhir_id = deterministic_fhir_id("Condition", cond_id, namespace=ns)
        cond_res: dict[str, Any] = {
            "resourceType": "Condition",
            "id": fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_CONDITION, trace, config.traceability_system
            ),
            "clinicalStatus": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                        "code": _non_empty(row.get("clinical_status")) or "active",
                    }
                ]
            },
            "code": {
                "coding": codings,
                "text": icd10_display or snomed_display or patho_group or icd10 or "Diagnostic",
            },
            "subject": {"reference": patient_ref},
        }

        ver_status = _non_empty(row.get("verification_status"))
        if ver_status:
            cond_res["verificationStatus"] = {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                        "code": ver_status,
                    }
                ]
            }
        if enc_ref:
            cond_res["encounter"] = {"reference": enc_ref}

        onset_dt = format_iso_datetime(row.get("onset_datetime") or row.get("onset_date"))
        if onset_dt:
            cond_res["onsetDateTime"] = onset_dt

        recorded = format_iso_date(row.get("recorded_date"))
        if recorded:
            cond_res["recordedDate"] = recorded

        ref_index.register("Condition", cond_id, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="Condition",
                fhir_id=fhir_id,
                profile_url=URI_PROFILE_CONDITION,
                resource=cond_res,
                traceability=trace,
                source_entity="conditions",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
