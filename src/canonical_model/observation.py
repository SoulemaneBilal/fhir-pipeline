"""Entité canonique CanonicalObservation (Examen / Observation).

Constante vitale, signe clinique ou analyse biologique de laboratoire.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01).
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalObservation(CanonicalBaseModel):
    """Constante vitale, signe clinique ou analyse biologique de laboratoire."""

    observation_id: str = Field(..., min_length=1, description="UUID v5 de la mesure")
    patient_id: str = Field(..., min_length=1, description="UUID v5 du patient associé")
    encounter_id: str = Field(..., min_length=1, description="UUID v5 de la consultation associée")
    category: Literal["vital-signs", "laboratory", "exam", "social-history"] = Field(
        ..., description="Catégorie standardisée d'observation"
    )
    loinc_code: str = Field(
        ..., min_length=1, description="Code standard LOINC (ex. 8310-5, 58900-2)"
    )
    loinc_display: str | None = Field(default=None, description="Libellé LOINC officiel")
    value_quantity: float | None = Field(
        default=None, description="Valeur numérique quantitative mesurée"
    )
    value_numeric: float | None = Field(
        default=None, description="Alias numérique de value_quantity"
    )
    value_unit: str | None = Field(default=None, description="Unité standardisée UCUM")
    unit: str | None = Field(default=None, description="Alias de value_unit")
    value_string: str | None = Field(
        default=None, description="Résultat qualitatif textuel (ex. Positif, Négatif)"
    )
    interpretation: Literal["N", "H", "L", "A"] | None = Field(
        default=None, description="Interprétation clinique standardisée"
    )
    observation_datetime: datetime | None = Field(
        default=None, description="Horodatage ISO de la mesure"
    )
    effective_date: date | None = Field(default=None, description="Date effective")
    effective_datetime: datetime | None = Field(
        default=None, description="Horodatage effectif synchronisé"
    )
    mpi_id: str | None = Field(default=None, description="Identifiant Maître Patient résolu")

    @field_validator("value_quantity", "value_numeric", mode="before")
    @classmethod
    def _clean_quantity_nan(cls, v: Any) -> Any:
        if v is not None and isinstance(v, float) and math.isnan(v):
            return None
        return v

    @field_validator("value_string", mode="before")
    @classmethod
    def _clean_empty_string(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("observation_datetime", "effective_datetime", mode="before")
    @classmethod
    def _parse_obs_datetime(cls, v: Any) -> Any:
        if isinstance(v, str):
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt
        if isinstance(v, datetime) and v.tzinfo is None:
            return v.replace(tzinfo=UTC)
        return v

    @field_validator("effective_date", mode="before")
    @classmethod
    def _parse_obs_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            return date.fromisoformat(v[:10])
        if isinstance(v, datetime):
            return v.date()
        return v

    @model_validator(mode="before")
    @classmethod
    def _sync_obs_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "value_quantity" in data and "value_numeric" not in data:
                data["value_numeric"] = data["value_quantity"]
            elif "value_numeric" in data and "value_quantity" not in data:
                data["value_quantity"] = data["value_numeric"]

            if "value_unit" in data and "unit" not in data:
                data["unit"] = data["value_unit"]
            elif "unit" in data and "value_unit" not in data:
                data["value_unit"] = data["unit"]

            if "observation_datetime" in data and "effective_datetime" not in data:
                data["effective_datetime"] = data["observation_datetime"]
            elif "effective_datetime" in data and "observation_datetime" not in data:
                data["observation_datetime"] = data["effective_datetime"]
        return data

    @model_validator(mode="after")
    def _validate_at_least_one_value(self) -> Self:
        if self.value_quantity is None and self.value_string is None:
            raise ValueError("At least one of 'value_quantity' or 'value_string' must be present")
        return self


# Alias bilingues et de commodité
Examen = CanonicalObservation
Observation = CanonicalObservation
