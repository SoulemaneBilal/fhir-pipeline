"""Entité canonique CanonicalImmunization (Vaccination).

Acte vaccinal administré selon le calendrier vaccinal PEV Togo.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalImmunization(CanonicalBaseModel):
    """Acte vaccinal administré selon le calendrier vaccinal PEV Togo."""

    immunization_id: str = Field(..., min_length=1, description="UUID v5 de l'acte vaccinal")
    patient_id: str = Field(..., min_length=1, description="UUID v5 de l'enfant ou patient vacciné")
    encounter_id: str = Field(..., min_length=1, description="UUID v5 de la consultation associée")
    facility_id: str = Field(
        ..., min_length=1, description="UUID v5 de la structure sanitaire réalisatrice"
    )
    vaccine_code: Literal[
        "BCG",
        "VPO",
        "PENTA",
        "PCV13",
        "ROTA",
        "RR",
        "VAA",
        "VPI",
        "MEN_A",
    ] = Field(..., description="Code antigène officiel PEV Togo")
    vaccine_display: str | None = Field(default=None, description="Libellé court en français")
    vaccine_name: str | None = Field(default=None, description="Nom complet ou commercial")
    atc_code: str | None = Field(default=None, description="Code ATC correspondant (J07...)")
    dose_number: int = Field(..., ge=1, le=5, description="Numéro de la dose vaccinale (1 à 5)")
    lot_number: str | None = Field(default=None, description="Numéro de lot pharmaceutique")
    occurrence_date: date | None = Field(default=None, description="Date d'administration")
    administered_date: datetime | None = Field(
        default=None, description="Horodatage d'administration"
    )
    administration_date: date | None = Field(
        default=None, description="Date d'administration synchronisée"
    )
    status: Literal["completed", "entered-in-error", "not-done"] = Field(
        default="completed", description="Statut de l'acte vaccinal"
    )
    mpi_id: str | None = Field(default=None, description="Identifiant Maître Patient résolu")

    @field_validator("vaccine_code", mode="before")
    @classmethod
    def _normalize_vaccine_code(cls, v: Any) -> Any:
        if isinstance(v, str):
            clean = v.strip().upper()
            mapping = {"POLIO": "VPO", "ROUGEOLE": "RR"}
            return mapping.get(clean, clean)
        return v

    @field_validator("occurrence_date", "administration_date", mode="before")
    @classmethod
    def _parse_imm_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            # date.fromisoformat strictly enforces YYYY-MM-DD
            return date.fromisoformat(v)
        if isinstance(v, datetime):
            return v.date()
        return v

    @field_validator("administered_date", mode="before")
    @classmethod
    def _parse_imm_datetime(cls, v: Any) -> Any:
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
    def _sync_imm_dates(cls, data: Any) -> Any:
        if isinstance(data, dict) and "administration_date" not in data:
            if "occurrence_date" in data:
                data["administration_date"] = data["occurrence_date"]
            elif "administered_date" in data:
                val = data["administered_date"]
                if isinstance(val, str):
                    data["administration_date"] = val[:10]
                elif isinstance(val, datetime):
                    data["administration_date"] = val.date()
                elif isinstance(val, date):
                    data["administration_date"] = val
        return data


# Alias bilingues et de commodité
Vaccination = CanonicalImmunization
