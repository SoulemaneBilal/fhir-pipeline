"""Module d'extraction et de chargement vers l'entrepôt OMOP CDM 5.4 (Étape 15).

Transforme les ressources FHIR R4 validées en tables OMOP CDM 5.4 (DuckDB, Parquet et
PostgreSQL ADR D-05), isole les agrégats DHIS2 dans gold_dhis2_indicators.parquet (INV-04)
et audite l'intégrité référentielle et le taux de concept 0 par domaine.
"""

from __future__ import annotations

from src.omop_etl.audit import (
    audit_referential_integrity,
    compute_concept_zero_metrics,
    generate_omop_etl_reports,
)
from src.omop_etl.ddl import (
    init_duckdb_omop_schema,
    load_omop_mapping_config,
    load_postgres_ddl_sql,
)
from src.omop_etl.pipeline import (
    OmopEtlPipeline,
    run_omop_etl_pipeline,
)
from src.omop_etl.postgres_loader import PostgresOmopLoader
from src.omop_etl.schemas import (
    DomainConceptMetrics,
    ForeignKeyCheckResult,
    OmopEtlSummary,
    OmopMappingConfig,
    ReferentialIntegrityReport,
)
from src.omop_etl.transformer import (
    OmopTransformedDataset,
    load_validated_fhir_resources,
    transform_fhir_to_omop,
)
from src.omop_etl.vocab import (
    ConceptResolution,
    OmopVocabularyLookup,
)

__all__ = [
    "ConceptResolution",
    "DomainConceptMetrics",
    "ForeignKeyCheckResult",
    "OmopEtlPipeline",
    "OmopEtlSummary",
    "OmopMappingConfig",
    "OmopTransformedDataset",
    "OmopVocabularyLookup",
    "PostgresOmopLoader",
    "ReferentialIntegrityReport",
    "audit_referential_integrity",
    "compute_concept_zero_metrics",
    "generate_omop_etl_reports",
    "init_duckdb_omop_schema",
    "load_omop_mapping_config",
    "load_postgres_ddl_sql",
    "load_validated_fhir_resources",
    "run_omop_etl_pipeline",
    "transform_fhir_to_omop",
]
