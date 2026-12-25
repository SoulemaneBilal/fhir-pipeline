"""Module du modèle canonique métier strict sous Pydantic v2.

Définit les entités pivot (Patient, Facility, Encounter, Condition, etc.)
isolant la logique métier des schémas d'entrée (Silver) et de sortie (FHIR, OMOP).
Fournit une double exportation bilingue (Anglais canonique / Français métier)
et le moteur de quarantaine résilient (QuarantineManager, QuarantineRecord).

Les entités sont désormais définies dans des fichiers dédiés par domaine clinique
dans le package ``src.canonical_model``.
"""

from src.canonical_model.aggregate import (
    CanonicalAggregateIndicator,
    IndicateurAgrege,
    IndicateurAgrégé,
)
from src.canonical_model.base import CanonicalBaseModel
from src.canonical_model.condition import (
    CanonicalCondition,
    Diagnostic,
)
from src.canonical_model.encounter import (
    CanonicalEncounter,
    Consultation,
)
from src.canonical_model.facility import (
    CanonicalFacility,
    Structure,
)
from src.canonical_model.immunization import (
    CanonicalImmunization,
    Vaccination,
)
from src.canonical_model.medication import (
    CanonicalMedication,
    Medicament,
    Médicament,
)
from src.canonical_model.observation import (
    CanonicalObservation,
    Examen,
    Observation,
)
from src.canonical_model.patient import (
    CanonicalPatient,
    Patient,
)
from src.canonical_model.pipeline import (
    CanonicalPipeline,
    PipelineResult,
    run_canonical_pipeline,
)
from src.canonical_model.pregnancy import (
    CanonicalPregnancy,
    Grossesse,
)
from src.canonical_model.quarantine import (
    CANONICAL_QUARANTINE_ARROW_SCHEMA,
    CANONICAL_QUARANTINE_SCHEMA,
    ERR_INVALID_REFERENCE,
    ERR_MISSING_FIELD,
    ERR_PYDANTIC_VALIDATION,
    VAL_ERR_CLINICAL_CONSISTENCY,
    VAL_ERR_EXTRA_FIELD,
    VAL_ERR_GEOGRAPHY,
    VAL_ERR_INTEGRITY,
    VAL_ERR_INVALID_CODE,
    VAL_ERR_INVALID_REFERENCE,
    VAL_ERR_MISSING_KEY,
    VAL_ERR_PYDANTIC,
    VAL_ERR_RANGE,
    VAL_ERR_SENTINEL_UNRESOLVED,
    VAL_ERR_TYPE_COERCION,
    VALID_ERROR_CODES,
    CanonicalErrorCode,
    CanonicalQuarantineManager,
    QuarantineEngine,
    QuarantineErrorCode,
    QuarantineManager,
    QuarantineRecord,
)
from src.canonical_model.transformers import (
    AggregateTransformer,
    BaseTransformer,
    ConditionTransformer,
    EncounterTransformer,
    FacilityTransformer,
    ImmunizationTransformer,
    MedicationTransformer,
    ObservationTransformer,
    PatientTransformer,
    PregnancyTransformer,
    TransformationResult,
)

__all__ = [
    # Modèle de base
    "CanonicalBaseModel",
    # 9 Entités canoniques (Anglais)
    "CanonicalPatient",
    "CanonicalFacility",
    "CanonicalEncounter",
    "CanonicalCondition",
    "CanonicalObservation",
    "CanonicalMedication",
    "CanonicalImmunization",
    "CanonicalPregnancy",
    "CanonicalAggregateIndicator",
    # 9 Alias bilingues (Français)
    "Patient",
    "Structure",
    "Consultation",
    "Diagnostic",
    "Examen",
    "Medicament",
    "Vaccination",
    "Grossesse",
    "IndicateurAgrege",
    # Variantes de commodité
    "Médicament",
    "IndicateurAgrégé",
    "Observation",
    # Moteur et schéma de quarantaine
    "QuarantineRecord",
    "QuarantineManager",
    "CanonicalQuarantineManager",
    "QuarantineEngine",
    "CANONICAL_QUARANTINE_SCHEMA",
    "CANONICAL_QUARANTINE_ARROW_SCHEMA",
    # Taxonomie d'erreurs
    "QuarantineErrorCode",
    "CanonicalErrorCode",
    "VAL_ERR_PYDANTIC",
    "VAL_ERR_MISSING_KEY",
    "VAL_ERR_EXTRA_FIELD",
    "VAL_ERR_INVALID_CODE",
    "VAL_ERR_TYPE_COERCION",
    "VAL_ERR_RANGE",
    "VAL_ERR_CLINICAL_CONSISTENCY",
    "VAL_ERR_GEOGRAPHY",
    "VAL_ERR_SENTINEL_UNRESOLVED",
    "VAL_ERR_INTEGRITY",
    "VAL_ERR_INVALID_REFERENCE",
    "ERR_PYDANTIC_VALIDATION",
    "ERR_MISSING_FIELD",
    "ERR_INVALID_REFERENCE",
    "VALID_ERROR_CODES",
    # Transformateurs
    "BaseTransformer",
    "TransformationResult",
    "PatientTransformer",
    "FacilityTransformer",
    "EncounterTransformer",
    "ConditionTransformer",
    "ObservationTransformer",
    "MedicationTransformer",
    "ImmunizationTransformer",
    "PregnancyTransformer",
    "AggregateTransformer",
    # Pipeline orchestrateur
    "CanonicalPipeline",
    "PipelineResult",
    "run_canonical_pipeline",
]
