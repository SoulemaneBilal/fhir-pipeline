"""Entités métiers du Modèle Canonique sous Pydantic v2 strict.

Ce module est conservé comme point d'entrée de compatibilité ascendante.
Les entités sont désormais définies dans des fichiers dédiés par domaine clinique :

- :mod:`src.canonical_model.patient`        -> CanonicalPatient
- :mod:`src.canonical_model.facility`       -> CanonicalFacility
- :mod:`src.canonical_model.encounter`      -> CanonicalEncounter
- :mod:`src.canonical_model.condition`      -> CanonicalCondition
- :mod:`src.canonical_model.observation`    -> CanonicalObservation
- :mod:`src.canonical_model.medication`     -> CanonicalMedication
- :mod:`src.canonical_model.immunization`   -> CanonicalImmunization
- :mod:`src.canonical_model.pregnancy`      -> CanonicalPregnancy
- :mod:`src.canonical_model.aggregate`      -> CanonicalAggregateIndicator

Tous les symboles publics sont ré-exportés ici pour préserver la compatibilité
avec les imports existants (``from src.canonical_model.models import ...``).
"""

from __future__ import annotations

from src.canonical_model.aggregate import (
    CanonicalAggregateIndicator,
    IndicateurAgrege,
    IndicateurAgrégé,
)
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
from src.canonical_model.pregnancy import (
    CanonicalPregnancy,
    Grossesse,
)

__all__ = [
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
]
