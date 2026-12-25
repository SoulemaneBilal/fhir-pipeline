"""Entité canonique CanonicalPregnancy (Grossesse).

Entité canonique représentant un suivi de grossesse ou un accouchement (SMI).
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01, INV-02).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Self

from pydantic import Field, ValidationInfo, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalPregnancy(CanonicalBaseModel):
    """Entité canonique représentant un suivi de grossesse ou un accouchement (SMI)."""

    pregnancy_id: str = Field(
        ..., min_length=1, description="UUID v5 unique de l'épisode obstétrical"
    )
    patient_id: str = Field(..., min_length=1, description="UUID de la patiente")
    mpi_id: str | None = Field(default=None, description="IUP déterministe TG-MPI-...")
    encounter_id: str | None = Field(default=None, description="UUID de la consultation")
    condition_id: str | None = Field(default=None, description="UUID du diagnostic SMI")
    facility_id: str | None = Field(default=None, description="UUID de la formation sanitaire")
    gestational_age_weeks: float | None = Field(
        default=None, ge=1.0, le=45.0, description="Âge gestationnel physiologique en semaines"
    )
    pregnancy_status: Literal["active", "completed", "delivered", "interrupted"] | None = Field(
        default="active", description="Statut clinique de la grossesse"
    )
    is_delivery: bool | None = Field(default=False, description="Indicateur d'acte d'accouchement")
    delivery_type: Literal["spontaneous_vaginal", "cesarean", "assisted", "none"] | None = Field(
        default="none", description="Modalité d'accouchement"
    )
    icd10_code: str | None = Field(default=None, description="Code CIM-10 (Z34.0, O80, O82)")
    icd10_display: str | None = Field(default=None, description="Libellé du diagnostic CIM-10")
    snomed_code: str | None = Field(default=None, description="Concept SNOMED CT")
    snomed_display: str | None = Field(default=None, description="Libellé SNOMED CT")
    estimated_delivery_date: date | None = Field(
        default=None, description="Date présumée d'accouchement"
    )
    recorded_date: date = Field(..., description="Date de constatation médicale")
    parity: int | None = Field(default=None, ge=0, description="Parité obstétricale")
    gravidity: int | None = Field(default=None, ge=0, description="Gestité obstétricale")
    outcome: str | None = Field(default=None, description="Issue de la grossesse")
    patient_gender: str | None = Field(
        default=None, description="Sexe biologique de contrôle pour l'invariant INV-02"
    )

    @field_validator("recorded_date", "estimated_delivery_date", mode="before")
    @classmethod
    def _parse_pregnancy_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            return date.fromisoformat(v[:10])
        if isinstance(v, datetime):
            return v.date()
        return v

    @model_validator(mode="after")
    def _validate_biological_inviolability(self, info: ValidationInfo) -> Self:
        """Règle INV-02 : Interdiction biologique absolue des grossesses masculines."""
        gender = self.patient_gender
        if info and info.context:
            ctx_gender = info.context.get("gender") or info.context.get("patient_gender")
            if ctx_gender:
                gender = ctx_gender
        if gender:
            normalized = str(gender).strip().lower()
            if normalized in ("male", "m", "homme", "masculin"):
                raise ValueError(
                    f"INV-02 violation: Pregnancy cannot be associated with a male patient (gender='{gender}')"
                )
        return self


# Alias bilingues et de commodité
Grossesse = CanonicalPregnancy
