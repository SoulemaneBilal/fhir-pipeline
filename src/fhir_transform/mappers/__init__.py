"""Fonctions de mapping dédiées par ressource FHIR R4 (Étape 12)."""

from __future__ import annotations

from src.fhir_transform.mappers.condition import map_conditions
from src.fhir_transform.mappers.encounter import map_encounters
from src.fhir_transform.mappers.immunization import map_immunizations
from src.fhir_transform.mappers.location import map_locations
from src.fhir_transform.mappers.measure_report import map_measure_reports
from src.fhir_transform.mappers.medication import map_medications
from src.fhir_transform.mappers.observation import map_observations
from src.fhir_transform.mappers.organization import map_organizations
from src.fhir_transform.mappers.patient import map_patients
from src.fhir_transform.mappers.procedure import map_procedures

__all__ = [
    "map_conditions",
    "map_encounters",
    "map_immunizations",
    "map_locations",
    "map_measure_reports",
    "map_medications",
    "map_observations",
    "map_organizations",
    "map_patients",
    "map_procedures",
]
