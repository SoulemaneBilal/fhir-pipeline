"""Entité canonique CanonicalCondition (Diagnostic).

Diagnostic médical clinique posé au cours d'un épisode de soins.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalCondition(CanonicalBaseModel):
    """Diagnostic médical clinique posé au cours d'un épisode de soins."""

    condition_id: str = Field(..., min_length=1, description="UUID v5 unique du diagnostic")
    patient_id: str = Field(..., min_length=1, description="UUID v5 du patient associé")
    encounter_id: str = Field(..., min_length=1, description="UUID v5 de la consultation associée")
    pathology_group: Literal[
        "Malaria",
        "ARI",
        "Diarrhea",
        "HIV",
        "TB",
        "HTA",
        "Diabetes",
        "SMI",
        "Malnutrition",
    ] = Field(..., description="L'une des 9 pathologies prioritaires togolaises (VAL-002)")
    icd10_code: str = Field(..., min_length=1, description="Code CIM-10 international")
    code: str | None = Field(default=None, description="Alias synchronisé avec icd10_code")
    icd10_display: str | None = Field(
        default=None, description="Libellé officiel CIM-10 en français"
    )
    snomed_code: str | None = Field(default=None, description="Concept ID standard SNOMED CT")
    snomed_display: str | None = Field(default=None, description="Libellé SNOMED CT")
    clinical_status: Literal[
        "active",
        "recurrence",
        "relapse",
        "inactive",
        "remission",
        "resolved",
    ] = Field(default="active", description="Statut clinique")
    verification_status: Literal[
        "unconfirmed",
        "provisional",
        "differential",
        "confirmed",
        "refuted",
        "entered-in-error",
    ] = Field(default="confirmed", description="Statut de confirmation")
    severity: Literal["mild", "moderate", "severe"] | None = Field(
        default=None, description="Gravité clinique"
    )
    onset_date: date | None = Field(default=None, description="Date d'apparition des symptômes")
    onset_datetime: datetime | None = Field(default=None, description="Horodatage complet de début")
    recorded_date: date | None = Field(
        default=None, description="Date d'enregistrement dans le dossier"
    )
    mpi_id: str | None = Field(default=None, description="Identifiant Maître Patient résolu")

    @field_validator("onset_date", "recorded_date", mode="before")
    @classmethod
    def _parse_condition_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            # date.fromisoformat strictly enforces YYYY-MM-DD
            return date.fromisoformat(v)
        if isinstance(v, datetime):
            return v.date()
        return v

    @field_validator("onset_datetime", mode="before")
    @classmethod
    def _parse_condition_datetime(cls, v: Any) -> Any:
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
    def _sync_condition_code_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "code" not in data and "icd10_code" in data:
                data["code"] = data["icd10_code"]
            elif "icd10_code" not in data and "code" in data:
                data["icd10_code"] = data["code"]
        return data


# Alias bilingues et de commodité
Diagnostic = CanonicalCondition
