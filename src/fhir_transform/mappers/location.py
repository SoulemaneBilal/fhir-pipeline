"""Mapper canonique -> FHIR R4 TogoLocation (formations sanitaires physiques FOSA)."""

from __future__ import annotations

import math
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
)
from src.terminology.uris import (
    BASE_URI,
    URI_CS_FACILITY_CATEGORY,
    URI_CS_HEALTH_DISTRICT,
    URI_EXT_DISTRICT_REF,
    URI_FACILITY,
    URI_PROFILE_LOCATION,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

URI_EXT_LOCAL_FACILITY: str = f"{BASE_URI}/StructureDefinition/local-facility-identifier"
VALID_FACILITY_CATEGORIES: frozenset[str] = frozenset({"CHU", "CHR", "Hospital", "CMS", "USP"})


def _is_valid_coord(val: Any, min_val: float, max_val: float) -> bool:
    """Vérifie qu'une coordonnée GPS est numérique, finie et dans les bornes WGS84."""
    if val is None:
        return False
    try:
        num = float(val)
    except (TypeError, ValueError):
        return False
    return math.isfinite(num) and min_val <= num <= max_val


def map_locations(
    facility_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Transforme les lignes canoniques `facility.parquet` en ressources `TogoLocation`.

    Args:
        facility_rows: Lignes canoniques des formations sanitaires.
        ref_index: Index centralisé des références FHIR (doit contenir les `Organization`).
        config: Configuration déclarative YAML.

    Returns:
        Tuple `(enregistrements_mappes, rejets_quarantaine)`.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []

    sorted_rows = sorted(
        facility_rows,
        key=lambda r: (str(r.get("facility_code") or ""), str(r.get("facility_id") or "")),
    )

    for row in sorted_rows:
        fac_id = str(row.get("facility_id") or "").strip()
        fac_code = str(row.get("facility_code") or "").strip()
        name = str(row.get("name") or "").strip()
        trace = extract_traceability(row, fallback_id=fac_id or fac_code or "unknown")

        if not (fac_id or fac_code) or not name:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Location",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_LOC_MISSING_REQUIRED",
                    error_message="facility_id/facility_code ou name manquant pour TogoLocation.",
                    raw_payload_json=str(row),
                )
            )
            continue

        business_key = fac_id or fac_code
        loc_fhir_id = deterministic_fhir_id("Location", business_key, namespace=ns)
        managing_org_ref = ref_index.resolve("Organization", fac_id) or ref_index.resolve(
            "Organization", fac_code
        )

        loc_res: dict[str, Any] = {
            "resourceType": "Location",
            "id": loc_fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_LOCATION, trace, config.traceability_system
            ),
            "status": "active" if bool(row.get("is_active", True)) else "inactive",
            "name": name,
        }

        if fac_code:
            loc_res["identifier"] = [{"system": URI_FACILITY, "value": fac_code}]

        category = str(row.get("category") or "").strip()
        if category in VALID_FACILITY_CATEGORIES:
            loc_res["type"] = [
                {
                    "coding": [
                        {
                            "system": URI_CS_FACILITY_CATEGORY,
                            "code": category,
                        }
                    ]
                }
            ]

        dist_code = str(row.get("district_code") or "").strip()
        reg_code = str(row.get("region_code") or "").strip()
        dist_name = str(row.get("district_name") or dist_code).strip()
        if dist_code or reg_code:
            addr: dict[str, str] = {"country": str(row.get("country_code") or "TG")}
            if dist_code:
                addr["district"] = dist_code
            if reg_code:
                addr["state"] = reg_code
            loc_res["address"] = addr

        lat = row.get("latitude")
        lon = row.get("longitude")
        if _is_valid_coord(lat, -90.0, 90.0) and _is_valid_coord(lon, -180.0, 180.0):
            loc_res["position"] = {"latitude": float(lat), "longitude": float(lon)}

        if managing_org_ref:
            loc_res["managingOrganization"] = {"reference": managing_org_ref}

        extensions: list[dict[str, Any]] = []
        if fac_code:
            extensions.append({"url": URI_EXT_LOCAL_FACILITY, "valueString": fac_code})
        if dist_code:
            extensions.append(
                {
                    "url": URI_EXT_DISTRICT_REF,
                    "valueCoding": {
                        "system": URI_CS_HEALTH_DISTRICT,
                        "code": dist_code,
                        "display": dist_name,
                    },
                }
            )
        if extensions:
            loc_res["extension"] = extensions

        aliases = [val for val in (fac_code, fac_id) if val]
        ref_index.register("Location", business_key, loc_fhir_id, aliases=aliases)
        records.append(
            MappedResourceRecord(
                resource_type="Location",
                fhir_id=loc_fhir_id,
                profile_url=URI_PROFILE_LOCATION,
                resource=loc_res,
                traceability=trace,
                source_entity="facility",
                hierarchy_depth=0,
            )
        )

    return records, quarantine
