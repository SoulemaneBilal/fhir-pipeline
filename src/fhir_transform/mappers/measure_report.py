"""Mapper agrégats DHIS2 -> FHIR R4 MeasureReport (strictement ségrégé INV-04)."""

from __future__ import annotations

import calendar
import hashlib
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from src.fhir_transform.ids import (
    ReferenceIndex,
    build_traceability_meta,
    deterministic_fhir_id,
    extract_traceability,
    namespace_from_url,
)
from src.fhir_transform.schemas import (
    FhirMappingConfig,
    FhirQuarantineRecord,
    MappedResourceRecord,
    TraceabilityMeta,
)
from src.terminology.uris import BASE_URI

if TYPE_CHECKING:
    from collections.abc import Sequence

URI_CS_DHIS2_INDICATORS: str = f"{BASE_URI}/cs/dhis2-indicators"


def _parse_dhis2_month_period(period_str: str) -> tuple[str, str] | None:
    """Convertit une période mensuelle DHIS2 `YYYYMM` en `(YYYY-MM-01, YYYY-MM-DD)`."""
    clean = period_str.strip()
    if len(clean) != 6 or not clean.isdigit():
        return None
    year = int(clean[:4])
    month = int(clean[4:6])
    if not (1 <= month <= 12):
        return None
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def map_measure_reports(
    aggregate_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les indicateurs agrégés DHIS2 en `MeasureReport` mensuels par district.

    Regroupe les lignes de `aggregate_indicators.parquet` par `(district_code, period)` :
    44 districts × 12 périodes mensuelles = 528 `MeasureReport` portant chacun les 10
    groupes d'indicateurs (5 280 valeurs intégralement conservées).
    Garantit l'invariant `INV-04` : aucune référence ni donnée individuelle de patient.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in aggregate_rows:
        dist_code = str(row.get("district_code") or row.get("org_unit_id") or "").strip()
        period_raw = str(row.get("period") or "").strip()
        trace = extract_traceability(
            row, fallback_id=str(row.get("indicator_id") or f"{dist_code}_{period_raw}")
        )
        if not dist_code or not period_raw or _parse_dhis2_month_period(period_raw) is None:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="MeasureReport",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_MR_INVALID_PERIOD_OR_DISTRICT",
                    error_message=(
                        f"district_code ('{dist_code}') ou période DHIS2 ('{period_raw}') invalide."
                    ),
                    raw_payload_json=str(row),
                )
            )
            continue
        grouped[(dist_code, period_raw)].append(row)

    for dist_code, period_raw in sorted(grouped):
        rows = sorted(
            grouped[(dist_code, period_raw)],
            key=lambda r: str(r.get("data_element_id") or ""),
        )
        first_row = rows[0]
        parsed_period = _parse_dhis2_month_period(period_raw)
        assert parsed_period is not None
        period_start, period_end = parsed_period

        org_ref = ref_index.resolve("Organization", dist_code)
        if not org_ref:
            trace_err = extract_traceability(first_row, fallback_id=f"{dist_code}_{period_raw}")
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="MeasureReport",
                    source_id=f"{dist_code}_{period_raw}",
                    source_file=trace_err.source_file,
                    source_row=trace_err.source_row,
                    content_hash=trace_err.content_hash,
                    error_code="FHIR_MAP_MR_BROKEN_ORG_REF",
                    error_message=(
                        f"Organization introuvable dans ReferenceIndex pour le district '{dist_code}'."
                    ),
                    raw_payload_json=str(first_row),
                )
            )
            continue

        business_key = f"{dist_code}:{period_raw}"
        fhir_id = deterministic_fhir_id("MeasureReport", business_key, namespace=ns)
        first_trace = extract_traceability(first_row, fallback_id=business_key)
        combined_hash = hashlib.sha256(
            "|".join(
                extract_traceability(r, fallback_id=str(r.get("indicator_id") or "")).content_hash
                for r in rows
            ).encode("utf-8")
        ).hexdigest()
        mr_trace = TraceabilityMeta(
            source_file=first_trace.source_file,
            source_row=first_trace.source_row,
            source_id=business_key,
            ingested_at=first_trace.ingested_at,
            content_hash=combined_hash,
        )

        groups: list[dict[str, Any]] = []
        for r in rows:
            de_id = str(r.get("data_element_id") or "").strip()
            de_name = str(r.get("data_element_name") or de_id).strip()
            raw_val = r.get("value")
            if raw_val is None:
                continue
            val_num = float(raw_val)
            groups.append(
                {
                    "code": {
                        "coding": [
                            {
                                "system": URI_CS_DHIS2_INDICATORS,
                                "code": de_id,
                                "display": de_name,
                            }
                        ],
                        "text": de_name,
                    },
                    "population": [
                        {
                            "code": {
                                "coding": [
                                    {
                                        "system": "http://terminology.hl7.org/CodeSystem/measure-population",
                                        "code": "measure-observation",
                                        "display": "Effectif agrégé DHIS2",
                                    }
                                ]
                            },
                            "count": int(round(val_num)),
                        }
                    ],
                    "measureScore": {"value": val_num},
                }
            )

        mr_res: dict[str, Any] = {
            "resourceType": "MeasureReport",
            "id": fhir_id,
            "meta": build_traceability_meta(None, mr_trace, config.traceability_system),
            "status": "complete",
            "type": "summary",
            "measure": config.measure_canonical_url,
            "subject": {"reference": org_ref},
            "date": f"{period_end}T23:59:59Z",
            "reporter": {"reference": org_ref},
            "period": {
                "start": f"{period_start}T00:00:00Z",
                "end": f"{period_end}T23:59:59Z",
            },
            "group": groups,
        }

        ref_index.register("MeasureReport", business_key, fhir_id)
        records.append(
            MappedResourceRecord(
                resource_type="MeasureReport",
                fhir_id=fhir_id,
                profile_url="",
                resource=mr_res,
                traceability=mr_trace,
                source_entity="aggregate_indicators",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
