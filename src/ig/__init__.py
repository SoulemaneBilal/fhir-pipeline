"""Module d'outillage pour le Guide d'Implémentation FHIR Togo.

Gère l'interface avec SUSHI (FSH), l'orchestration du build conteneurisé (ADR D-07),
la publication HTML de l'IG et la validation de conformité des ressources FHIR R4
contre les 9 profils nationaux togolais.
"""

from __future__ import annotations

from src.ig.builder import (
    BuildResult,
    build_ig,
    is_sushi_runtime_available,
    verify_compiled_artifacts,
)
from src.ig.publisher import (
    PublishResult,
    generate_offline_ig_site,
    is_ig_publisher_available,
    publish_ig,
)
from src.ig.validator import (
    DatasetValidationSummary,
    ResourceValidator,
    ValidationErrorDetail,
    ValidationReport,
)
from src.ig.valueset_parity import (
    ValueSetParityError,
    check_all_value_sets,
)

__all__ = [
    "BuildResult",
    "DatasetValidationSummary",
    "PublishResult",
    "ResourceValidator",
    "ValidationErrorDetail",
    "ValidationReport",
    "ValueSetParityError",
    "build_ig",
    "check_all_value_sets",
    "generate_offline_ig_site",
    "is_ig_publisher_available",
    "is_sushi_runtime_available",
    "publish_ig",
    "verify_compiled_artifacts",
]
