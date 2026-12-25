"""Entité canonique CanonicalMedication (Médicament).

Prescription ou délivrance médicamenteuse conforme à la classification ATC OMS.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalMedication(CanonicalBaseModel):
    """Prescription ou délivrance médicamenteuse conforme à la classification ATC OMS."""

    prescription_id: str = Field(..., min_length=1, description="UUID v5 de la prescription")
    medication_id: str | None = Field(
        default=None, description="Alias synchronisé avec prescription_id"
    )
    medication_request_id: str | None = Field(
        default=None, description="Identifiant FHIR de la demande"
    )
    patient_id: str = Field(..., min_length=1, description="UUID v5 du patient associé")
    encounter_id: str = Field(..., min_length=1, description="UUID v5 de la consultation associée")
    atc_code: str = Field(
        ..., min_length=1, description="Code officiel ATC OMS (ex. P01BF01, A07CA)"
    )
    atc_display: str | None = Field(
        default=None, description="Dénomination Commune Internationale (DCI)"
    )
    medication_name: str = Field(
        ..., min_length=1, description="Nom commercial ou usuel du médicament"
    )
    dosage_instruction: str | None = Field(
        default=None, description="Posologie et instructions d'administration"
    )
    quantity: float = Field(..., gt=0, description="Quantité totale prescrite strictement positive")
    duration_days: int = Field(
        ..., gt=0, description="Durée de traitement en jours strictement positive"
    )
    prescribed_date: date | None = Field(default=None, description="Date de prescription")
    authored_on: datetime | None = Field(default=None, description="Horodatage ISO de rédaction")
    status: Literal[
        "active",
        "on-hold",
        "cancelled",
        "completed",
        "stopped",
        "draft",
    ] = Field(..., description="Statut de l'ordonnance médicale")
    mpi_id: str | None = Field(default=None, description="Identifiant Maître Patient résolu")

    @field_validator("prescribed_date", mode="before")
    @classmethod
    def _parse_med_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            return date.fromisoformat(v[:10])
        if isinstance(v, datetime):
            return v.date()
        return v

    @field_validator("authored_on", mode="before")
    @classmethod
    def _parse_med_datetime(cls, v: Any) -> Any:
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
    def _sync_med_ids(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "prescription_id" not in data and "medication_id" in data:
                data["prescription_id"] = data["medication_id"]
            elif "medication_id" not in data and "prescription_id" in data:
                data["medication_id"] = data["prescription_id"]
        return data


# Alias bilingues et de commodité
Medicament = CanonicalMedication
Médicament = CanonicalMedication
