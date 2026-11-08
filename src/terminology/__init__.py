"""Module de normalisation et d'alignement terminologique médical (Étapes 2 et 10).

Gère :
- Le référentiel géographique et sanitaire du Togo (`geography`).
- Le catalogue des 9 pathologies prioritaires et le mock Athena OMOP CDM 5.4 (`pathologies`).
- Les schémas stricts Pydantic v2 d'alignement (`schemas`).
- Le store analytique DuckDB et le cache OHDSI Athena hors-ligne (`athena`).
- Le moteur d'alignement à 3 niveaux Exact / RapidFuzz / Revue humaine (`mapper`).
- Les exports FHIR R4 `ConceptMap` et `ValueSet` en français `fr-TG` (`fhir_exports`).
"""

from __future__ import annotations

from src.terminology.athena import (
    TerminologyDuckDBStore,
    fetch_athena_vocabularies,
    normalize_clinical_term,
    validate_athena_cache,
)
from src.terminology.fhir_exports import (
    build_fhir_concept_maps,
    build_fhir_value_sets_fr,
    export_terminology_fhir_resources,
)
from src.terminology.mapper import (
    TerminologyMapper,
    run_terminology_mapping_pipeline,
)
from src.terminology.schemas import (
    AthenaCacheResult,
    DomainMappingMetrics,
    MappingLevel,
    MappingMethod,
    MappingStatus,
    TerminologyMappingRecord,
    TerminologyMappingReport,
)

__all__ = [
    "AthenaCacheResult",
    "DomainMappingMetrics",
    "MappingLevel",
    "MappingMethod",
    "MappingStatus",
    "TerminologyDuckDBStore",
    "TerminologyMapper",
    "TerminologyMappingRecord",
    "TerminologyMappingReport",
    "build_fhir_concept_maps",
    "build_fhir_value_sets_fr",
    "export_terminology_fhir_resources",
    "fetch_athena_vocabularies",
    "normalize_clinical_term",
    "run_terminology_mapping_pipeline",
    "validate_athena_cache",
]
