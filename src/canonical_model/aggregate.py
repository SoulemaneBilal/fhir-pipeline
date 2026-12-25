"""Entité canonique CanonicalAggregateIndicator (Indicateur Agrégé).

Entité canonique représentant un indicateur sanitaire agrégé issu de DHIS2.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01, INV-04).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import Field, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalAggregateIndicator(CanonicalBaseModel):
    """Entité canonique représentant un indicateur sanitaire agrégé issu de DHIS2."""

    data_element_id: str = Field(
        ..., min_length=1, description="Identifiant unique de l'indicateur DHIS2"
    )
    data_element_name: str | None = Field(default=None, description="Libellé de l'indicateur")
    period: str = Field(..., min_length=6, max_length=8, description="Période normalisée YYYYMM")
    org_unit_id: str = Field(..., min_length=1, description="Identifiant de l'unité d'organisation")
    district_code: str | None = Field(
        default=None, description="Code officiel du district togolais"
    )
    org_unit_name: str | None = Field(default=None, description="Nom de l'unité sanitaire")
    district_name: str | None = Field(default=None, description="Nom lisible du district")
    region_code: str | None = Field(default=None, description="Code région sanitaire togolaise")
    category_option_combo: str = Field(
        default="COC_DEFAULT", description="Désagrégation démographique"
    )
    attribute_option_combo: str | None = Field(
        default="AOC_DEFAULT", description="Désagrégation attributaire"
    )
    value: int = Field(..., ge=0, description="Valeur statistique agrégée non-négative")
    stored_by: str | None = Field(default=None, description="Opérateur ou système source")
    created: datetime | None = Field(default=None, description="Horodatage de création initial")
    last_updated: datetime | None = Field(
        default=None, description="Horodatage de dernière mise à jour"
    )
    indicator_id: str | None = Field(
        default=None, description="Identifiant unique de l'instance d'agrégat"
    )

    @field_validator("created", "last_updated", mode="before")
    @classmethod
    def _parse_aggregate_datetime(cls, v: Any) -> Any:
        if isinstance(v, str):
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt
        if isinstance(v, datetime) and v.tzinfo is None:
            return v.replace(tzinfo=UTC)
        return v

    @model_validator(mode="before")
    @classmethod
    def _forbid_patient_conflation(cls, data: Any) -> Any:
        """Garantit l'étanchéité absolue entre les agrégats statistiques et les données individuelles."""
        if isinstance(data, dict):
            forbidden = {"patient_id", "mpi_id", "subject", "subject_id", "encounter_id"}
            violation = forbidden.intersection(data.keys())
            if violation:
                raise ValueError(
                    f"Absolute segregation violation: CanonicalAggregateIndicator cannot contain patient references: {sorted(violation)}"
                )
        return data


# Alias bilingues et de commodité
IndicateurAgrege = CanonicalAggregateIndicator
IndicateurAgrégé = CanonicalAggregateIndicator
