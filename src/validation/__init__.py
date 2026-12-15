"""Module de validation syntaxique et sémantique officielle FHIR R4 (Étape 13).

Pilote le validateur officiel HL7 (validator_cli.jar) ou le moteur hors-ligne IG Togo,
classe les messages (error/warning/information), isole les rejets dans data/quarantine/
et calcule le taux de récupération contre la vérité terrain.
"""

from __future__ import annotations

from src.validation.engine import (
    FhirValidationEngine,
    run_fhir_validation_pipeline,
)
from src.validation.hl7_runner import (
    build_hl7_validator_command,
    is_hl7_validator_available,
    parse_hl7_text_output,
    parse_operation_outcome,
    validate_bundle_local,
    validate_bundle_with_hl7,
)
from src.validation.quarantine import (
    filter_bundle_and_collect_rejections,
    write_rejection_registry,
)
from src.validation.recovery import (
    compute_recovery_metrics,
    generate_validation_reports,
)
from src.validation.schemas import (
    BundleValidationResult,
    DomainRecoveryMetrics,
    IssueSeverity,
    RejectionRecord,
    ValidationIssue,
    ValidationRunSummary,
)

__all__ = [
    "BundleValidationResult",
    "DomainRecoveryMetrics",
    "FhirValidationEngine",
    "IssueSeverity",
    "RejectionRecord",
    "ValidationIssue",
    "ValidationRunSummary",
    "build_hl7_validator_command",
    "compute_recovery_metrics",
    "filter_bundle_and_collect_rejections",
    "generate_validation_reports",
    "is_hl7_validator_available",
    "parse_hl7_text_output",
    "parse_operation_outcome",
    "run_fhir_validation_pipeline",
    "validate_bundle_local",
    "validate_bundle_with_hl7",
    "write_rejection_registry",
]
