"""Module de génération des jeux de données d'apprentissage pour l'IA (Étape 17).

Produit les tables OMOP pseudonymisées et les tables dénormalisées (séparation
stricte variables explicatives / cibles) en Apache Parquet et miroir CSV, avec
pseudonymisation salée HMAC-SHA256 (VAL-005), contrats Pandera stricts, audit
anti-fuite d'identifiants directs et Datasheet éthique Gebru et al.
"""

from __future__ import annotations

from src.export_ai.builder import (
    DEFAULT_AI_OUTPUT_DIR,
    DEFAULT_OMOP_DUCKDB_PATH,
    generate_ai_exports,
)
from src.export_ai.contracts import (
    ALL_AI_PANDERA_SCHEMAS,
    CONDITION_PSEUDO_SCHEMA,
    DRUG_PSEUDO_SCHEMA,
    MEASUREMENT_PSEUDO_SCHEMA,
    PATIENT_FEATURES_SCHEMA,
    PATIENT_TARGETS_SCHEMA,
    PERSON_PSEUDO_SCHEMA,
    PROCEDURE_PSEUDO_SCHEMA,
    VISIT_FEATURES_SCHEMA,
    VISIT_PSEUDO_SCHEMA,
    VISIT_TARGETS_SCHEMA,
)
from src.export_ai.datasheet import (
    DEFAULT_DATASHEET_OUTPUT_PATH,
    DEFAULT_DOCS_DATASHEET_COPY_PATH,
    generate_ai_datasheet,
)
from src.export_ai.pseudonymizer import (
    DEFAULT_AI_EXPORT_CONFIG_PATH,
    DirectIdentifierLeakError,
    audit_no_direct_identifiers,
    hmac_pseudonymize,
    load_ai_export_config,
    resolve_pseudonymization_salt,
)
from src.export_ai.schemas import (
    AiExportConfig,
    AiExportSummary,
    ExportedTableArtifact,
    PrivacyAuditResult,
)

__all__ = [
    "ALL_AI_PANDERA_SCHEMAS",
    "CONDITION_PSEUDO_SCHEMA",
    "DEFAULT_AI_EXPORT_CONFIG_PATH",
    "DEFAULT_AI_OUTPUT_DIR",
    "DEFAULT_DATASHEET_OUTPUT_PATH",
    "DEFAULT_DOCS_DATASHEET_COPY_PATH",
    "DEFAULT_OMOP_DUCKDB_PATH",
    "DRUG_PSEUDO_SCHEMA",
    "MEASUREMENT_PSEUDO_SCHEMA",
    "PATIENT_FEATURES_SCHEMA",
    "PATIENT_TARGETS_SCHEMA",
    "PERSON_PSEUDO_SCHEMA",
    "PROCEDURE_PSEUDO_SCHEMA",
    "VISIT_FEATURES_SCHEMA",
    "VISIT_PSEUDO_SCHEMA",
    "VISIT_TARGETS_SCHEMA",
    "AiExportConfig",
    "AiExportSummary",
    "DirectIdentifierLeakError",
    "ExportedTableArtifact",
    "PrivacyAuditResult",
    "audit_no_direct_identifiers",
    "generate_ai_datasheet",
    "generate_ai_exports",
    "hmac_pseudonymize",
    "load_ai_export_config",
    "resolve_pseudonymization_salt",
]
