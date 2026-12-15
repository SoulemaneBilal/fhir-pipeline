"""Mapper canonique -> FHIR R4 TogoOrganization (hiérarchie MSHP -> DRS -> DPS -> FOSA)."""

from __future__ import annotations

import hashlib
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
from src.terminology.uris import (
    BASE_URI,
    URI_CS_HEALTH_DISTRICT,
    URI_DISTRICT,
    URI_EXT_DISTRICT_REF,
    URI_FACILITY,
    URI_PROFILE_ORGANIZATION,
    URI_REGION,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

URI_EXT_LOCAL_FACILITY: str = f"{BASE_URI}/StructureDefinition/local-facility-identifier"
MSHP_BUSINESS_KEY: str = "TG-MSHP-NATIONAL"


def map_organizations(
    facility_rows: Sequence[dict[str, Any]],
    ref_index: ReferenceIndex,
    config: FhirMappingConfig,
) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord]]:
    """Construit la hiérarchie complète des `TogoOrganization` sur 4 niveaux administratifs.

    Ordre hiérarchique (`hierarchy_depth`) garanti pour les références `partOf` :
    - 0 : Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)
    - 1 : 6 Directions Régionales de la Santé (DRS)
    - 2 : 44 Directions Préfectorales / Districts Sanitaires (DPS)
    - 3 : 185 Formations Sanitaires (FOSA)

    Args:
        facility_rows: Lignes canoniques de `facility.parquet`.
        ref_index: Index centralisé des références FHIR.
        config: Configuration déclarative YAML.

    Returns:
        Tuple `(enregistrements_mappes, rejets_quarantaine)`.
    """
    ns = namespace_from_url(config.namespace_url)
    records: list[MappedResourceRecord] = []
    quarantine: list[FhirQuarantineRecord] = []

    if not facility_rows:
        return records, quarantine

    sorted_rows = sorted(
        facility_rows,
        key=lambda r: (str(r.get("facility_code") or ""), str(r.get("facility_id") or "")),
    )
    first_trace = extract_traceability(sorted_rows[0], fallback_id=MSHP_BUSINESS_KEY)

    # Niveau 0 : MSHP National
    mshp_id = deterministic_fhir_id("Organization", MSHP_BUSINESS_KEY, namespace=ns)
    mshp_trace = TraceabilityMeta(
        source_file=first_trace.source_file,
        source_row=0,
        source_id=MSHP_BUSINESS_KEY,
        ingested_at=first_trace.ingested_at,
        content_hash=hashlib.sha256(MSHP_BUSINESS_KEY.encode("utf-8")).hexdigest(),
    )
    mshp_res: dict[str, Any] = {
        "resourceType": "Organization",
        "id": mshp_id,
        "meta": build_traceability_meta(
            URI_PROFILE_ORGANIZATION, mshp_trace, config.traceability_system
        ),
        "identifier": [{"system": URI_FACILITY, "value": MSHP_BUSINESS_KEY}],
        "active": True,
        "type": [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                        "code": "govt",
                        "display": "Government",
                    }
                ]
            }
        ],
        "name": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
        "address": [{"country": "TG"}],
    }
    mshp_ref = ref_index.register("Organization", MSHP_BUSINESS_KEY, mshp_id)
    records.append(
        MappedResourceRecord(
            resource_type="Organization",
            fhir_id=mshp_id,
            profile_url=URI_PROFILE_ORGANIZATION,
            resource=mshp_res,
            traceability=mshp_trace,
            source_entity="administrative_hierarchy",
            hierarchy_depth=0,
        )
    )

    # Niveau 1 : Régions sanitaires (DRS)
    regions_seen: dict[str, str] = {}
    districts_seen: dict[str, tuple[str, str]] = {}
    for row in sorted_rows:
        reg_code = str(row.get("region_code") or "").strip()
        reg_name = str(row.get("region_name") or reg_code).strip()
        if reg_code and reg_code not in regions_seen:
            regions_seen[reg_code] = reg_name
        dist_code = str(row.get("district_code") or "").strip()
        dist_name = str(row.get("district_name") or dist_code).strip()
        if dist_code and dist_code not in districts_seen:
            districts_seen[dist_code] = (dist_name, reg_code)

    for reg_code in sorted(regions_seen):
        reg_name = regions_seen[reg_code]
        reg_id = deterministic_fhir_id("Organization", f"REGION:{reg_code}", namespace=ns)
        reg_trace = TraceabilityMeta(
            source_file=first_trace.source_file,
            source_row=0,
            source_id=reg_code,
            ingested_at=first_trace.ingested_at,
            content_hash=hashlib.sha256(f"REGION:{reg_code}".encode()).hexdigest(),
        )
        reg_res: dict[str, Any] = {
            "resourceType": "Organization",
            "id": reg_id,
            "meta": build_traceability_meta(
                URI_PROFILE_ORGANIZATION, reg_trace, config.traceability_system
            ),
            "identifier": [{"system": URI_REGION, "value": reg_code}],
            "active": True,
            "type": [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                            "code": "govt",
                            "display": "Direction Régionale de la Santé",
                        }
                    ]
                }
            ],
            "name": f"Direction Régionale de la Santé — {reg_name}",
            "partOf": {"reference": mshp_ref},
            "address": [{"state": reg_code, "country": "TG"}],
        }
        ref_index.register("Organization", reg_code, reg_id, aliases=[f"REGION:{reg_code}"])
        records.append(
            MappedResourceRecord(
                resource_type="Organization",
                fhir_id=reg_id,
                profile_url=URI_PROFILE_ORGANIZATION,
                resource=reg_res,
                traceability=reg_trace,
                source_entity="administrative_hierarchy",
                hierarchy_depth=1,
            )
        )

    # Niveau 2 : Districts sanitaires (DPS)
    for dist_code in sorted(districts_seen):
        dist_name, reg_code = districts_seen[dist_code]
        dist_id = deterministic_fhir_id("Organization", f"DISTRICT:{dist_code}", namespace=ns)
        dist_trace = TraceabilityMeta(
            source_file=first_trace.source_file,
            source_row=0,
            source_id=dist_code,
            ingested_at=first_trace.ingested_at,
            content_hash=hashlib.sha256(f"DISTRICT:{dist_code}".encode()).hexdigest(),
        )
        parent_ref = ref_index.resolve("Organization", reg_code) or mshp_ref
        dist_res: dict[str, Any] = {
            "resourceType": "Organization",
            "id": dist_id,
            "meta": build_traceability_meta(
                URI_PROFILE_ORGANIZATION, dist_trace, config.traceability_system
            ),
            "identifier": [{"system": URI_DISTRICT, "value": dist_code}],
            "active": True,
            "type": [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                            "code": "govt",
                            "display": "District Sanitaire",
                        }
                    ]
                }
            ],
            "name": f"District Sanitaire — {dist_name}",
            "partOf": {"reference": parent_ref},
            "address": [{"district": dist_code, "state": reg_code, "country": "TG"}],
            "extension": [
                {
                    "url": URI_EXT_DISTRICT_REF,
                    "valueCoding": {
                        "system": URI_CS_HEALTH_DISTRICT,
                        "code": dist_code,
                        "display": dist_name,
                    },
                }
            ],
        }
        ref_index.register("Organization", dist_code, dist_id, aliases=[f"DISTRICT:{dist_code}"])
        records.append(
            MappedResourceRecord(
                resource_type="Organization",
                fhir_id=dist_id,
                profile_url=URI_PROFILE_ORGANIZATION,
                resource=dist_res,
                traceability=dist_trace,
                source_entity="administrative_hierarchy",
                hierarchy_depth=2,
            )
        )

    # Niveau 3 : Formations Sanitaires (FOSA)
    for row in sorted_rows:
        fac_id = str(row.get("facility_id") or "").strip()
        fac_code = str(row.get("facility_code") or "").strip()
        name = str(row.get("name") or "").strip()
        trace = extract_traceability(row, fallback_id=fac_id or fac_code or "unknown")

        if not (fac_id or fac_code) or not name:
            quarantine.append(
                FhirQuarantineRecord(
                    entity_type="Organization",
                    source_id=trace.source_id,
                    source_file=trace.source_file,
                    source_row=trace.source_row,
                    content_hash=trace.content_hash,
                    error_code="FHIR_MAP_ORG_MISSING_REQUIRED",
                    error_message="facility_id/facility_code ou name manquant pour TogoOrganization.",
                    raw_payload_json=str(row),
                )
            )
            continue

        business_key = fac_id or fac_code
        org_fhir_id = deterministic_fhir_id("Organization", business_key, namespace=ns)
        dist_code = str(row.get("district_code") or "").strip()
        reg_code = str(row.get("region_code") or "").strip()
        dist_name = str(row.get("district_name") or dist_code).strip()
        parent_ref = (
            ref_index.resolve("Organization", dist_code)
            or ref_index.resolve("Organization", reg_code)
            or mshp_ref
        )

        identifiers: list[dict[str, str]] = []
        if fac_code:
            identifiers.append({"system": URI_FACILITY, "value": fac_code})
        if fac_id and fac_id != fac_code:
            identifiers.append({"system": URI_FACILITY, "value": fac_id})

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

        org_res: dict[str, Any] = {
            "resourceType": "Organization",
            "id": org_fhir_id,
            "meta": build_traceability_meta(
                URI_PROFILE_ORGANIZATION, trace, config.traceability_system
            ),
            "identifier": identifiers,
            "active": bool(row.get("is_active", True)),
            "type": [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                            "code": "prov",
                            "display": "Healthcare Provider",
                        }
                    ]
                }
            ],
            "name": name,
            "partOf": {"reference": parent_ref},
        }
        if dist_code or reg_code:
            addr: dict[str, str] = {"country": str(row.get("country_code") or "TG")}
            if dist_code:
                addr["district"] = dist_code
            if reg_code:
                addr["state"] = reg_code
            org_res["address"] = [addr]
        if extensions:
            org_res["extension"] = extensions

        aliases = [val for val in (fac_code, fac_id) if val]
        ref_index.register("Organization", business_key, org_fhir_id, aliases=aliases)
        records.append(
            MappedResourceRecord(
                resource_type="Organization",
                fhir_id=org_fhir_id,
                profile_url=URI_PROFILE_ORGANIZATION,
                resource=org_res,
                traceability=trace,
                source_entity="facility",
                hierarchy_depth=3,
            )
        )

    return records, quarantine
