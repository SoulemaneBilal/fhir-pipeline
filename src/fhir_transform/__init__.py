"""Module de transformation du modèle canonique vers HL7 FHIR R4 (4.0.1).

Génère des Bundles transactionnels ordonnés topologiquement avec identifiants
déterministes UUID v5 basés sur fhir.resources 7.1.0, résolution centralisée des
références et quarantaine non-bloquante.
"""

from __future__ import annotations

from src.fhir_transform.bundler import (
    assemble_transaction_bundles,
    sort_resources_topologically,
)
from src.fhir_transform.config import load_fhir_mapping_config
from src.fhir_transform.ids import (
    TOGO_FHIR_NAMESPACE,
    ReferenceIndex,
    deterministic_fhir_id,
)
from src.fhir_transform.pipeline import (
    FhirTransformPipeline,
    run_fhir_transform_pipeline,
)
from src.fhir_transform.schemas import (
    FhirGenerationSummary,
    FhirMappingConfig,
    FhirQuarantineRecord,
    MappedResourceRecord,
    ReferenceAuditResult,
    TraceabilityMeta,
)

__all__ = [
    "TOGO_FHIR_NAMESPACE",
    "FhirGenerationSummary",
    "FhirMappingConfig",
    "FhirQuarantineRecord",
    "FhirTransformPipeline",
    "MappedResourceRecord",
    "ReferenceAuditResult",
    "ReferenceIndex",
    "TraceabilityMeta",
    "assemble_transaction_bundles",
    "deterministic_fhir_id",
    "load_fhir_mapping_config",
    "run_fhir_transform_pipeline",
    "sort_resources_topologically",
]
