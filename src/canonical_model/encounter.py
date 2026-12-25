"""Entité canonique CanonicalEncounter (Consultation).

Consultation ou épisode de soins ambulatoire, hospitalier ou d'urgence.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalEncounter(CanonicalBaseModel):
    """Consultation ou épisode de soins ambulatoire, hospitalier ou d'urgence."""

    encounter_id: str = Field(..., min_length=1, description="UUID v5 de la consultation")
    patient_id: str = Field(..., min_length=1, description="UUID v5 du patient associé")
    mpi_id: str | None = Field(default=None, description="Identifiant Maître Patient résolu")
    facility_id: str = Field(..., min_length=1, description="UUID v5 de la formation sanitaire")
    facility_code: str | None = Field(default=None, description="Code FOSA de l'établissement")
    facility_name: str | None = Field(default=None, description="Libellé de l'établissement")
    facility_category: str | None = Field(default=None, description="Catégorie de la structure")
    pyramid_level: int | None = Field(
        default=None, ge=1, le=4, description="Échelon sanitaire 1 à 4"
    )
    district_code: str | None = Field(default=None, description="District sanitaire")
    region_code: str | None = Field(default=None, description="Région sanitaire")
    encounter_class: Literal["ambulatory", "inpatient", "emergency"] = Field(
        default="ambulatory", description="Classe de consultation"
    )
    encounter_type: str = Field(..., min_length=1, description="Modalité de prise en charge")
    start_date: date | None = Field(default=None, description="Date de début YYYY-MM-DD")
    start_datetime: datetime | None = Field(default=None, description="Horodatage ISO de début")
    end_date: date | None = Field(default=None, description="Date de fin YYYY-MM-DD")
    end_datetime: datetime | None = Field(default=None, description="Horodatage ISO de fin")
    period_start: datetime | None = Field(
        default=None, description="Début effectif de consultation"
    )
    period_end: datetime | None = Field(default=None, description="Fin effective de consultation")
    reason_code: str = Field(..., min_length=1, description="Code motif CIM-10")
    reason_display: str | None = Field(default=None, description="Libellé du motif en français")
    status: Literal["finished", "planned", "arrived", "in-progress", "cancelled"] = Field(
        default="finished", description="Statut de l'épisode de soins"
    )
    referral_from_facility_id: str | None = Field(
        default=None, description="Structure sanitaire d'origine en cas de transfert"
    )
    discharge_disposition: str | None = Field(default=None, description="Modalité de sortie")

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def _parse_encounter_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            return date.fromisoformat(v[:10])
        if isinstance(v, datetime):
            return v.date()
        return v

    @field_validator("start_datetime", "end_datetime", "period_start", "period_end", mode="before")
    @classmethod
    def _parse_encounter_datetime(cls, v: Any) -> Any:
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
    def _sync_encounter_periods(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        # Synchronize period_start and start_datetime
        if "period_start" not in d and "start_datetime" in d:
            d["period_start"] = d["start_datetime"]
        elif "start_datetime" not in d and "period_start" in d:
            d["start_datetime"] = d["period_start"]

        # Synchronize period_end and end_datetime
        if "period_end" not in d and "end_datetime" in d:
            d["period_end"] = d["end_datetime"]
        elif "end_datetime" not in d and "period_end" in d:
            d["end_datetime"] = d["period_end"]
        return d

    @model_validator(mode="after")
    def _validate_period_chronology(self) -> Self:
        p_start = self.period_start or self.start_datetime
        p_end = self.period_end or self.end_datetime
        if p_start is not None and p_end is not None and p_end < p_start:
            raise ValueError(f"period_end ({p_end}) ne peut pas précéder period_start ({p_start})")
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.end_date < self.start_date
        ):
            raise ValueError(
                f"end_date ({self.end_date}) ne peut pas précéder start_date ({self.start_date})"
            )
        return self


# Alias bilingues et de commodité
Consultation = CanonicalEncounter
