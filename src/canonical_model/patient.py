"""Entité canonique CanonicalPatient (Patient).

Entité Patient Canonique unifiée avec identifiant Master Patient Index.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01, INV-02).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalPatient(CanonicalBaseModel):
    """Entité Patient Canonique unifiée avec identifiant Master Patient Index."""

    patient_id: str = Field(
        ..., min_length=1, description="Identifiant local patient (UUID source)"
    )
    mpi_id: str = Field(
        ..., min_length=15, description="Identifiant Maître Patient (TG-MPI-{UUIDv5})"
    )
    identifier_system: str = Field(
        default="http://interop-sante.gouv.tg/fhir/sid/patient-local",
        description="URI d'autorité émettrice",
    )
    identifier_value: str | None = Field(
        default=None, description="Matricule lisible TG-PAT-XXXXXXX"
    )
    nni: str = Field(..., min_length=7, description="Numéro National d'Identification togolais")
    family_name: str = Field(..., min_length=1, description="Patronyme togolais")
    given_name: str = Field(..., min_length=1, description="Prénom usuel togolais")
    gender: Literal["male", "female", "other", "unknown"] = Field(
        ..., description="Sexe biologique / administratif"
    )
    birth_date: date = Field(..., description="Date de naissance YYYY-MM-DD")
    is_estimated_birth_date: bool = Field(
        default=False, description="Indicateur d'âge approximatif"
    )
    estimated_age_flag: bool = Field(default=False, description="Alias d'âge approximatif VAL-003")
    age_precision: Literal["exact", "approximate-year"] = Field(
        default="exact", description="Précision de date"
    )
    phone_number: str | None = Field(
        default=None, description="Numéro de téléphone togolais ou None"
    )

    # Attributs d'adresse et de résidence
    address_region_code: str = Field(..., min_length=1, description="Code région sanitaire TG-XXX")
    address_district_code: str = Field(
        ..., min_length=1, description="Code district sanitaire TG-XXX-XXX"
    )
    address_city: str = Field(..., min_length=1, description="Ville ou localité de résidence")
    address_country: str = Field(default="Togo", description="Pays de résidence")
    country_code: str = Field(default="TG", description="Code pays ISO alpha-2")
    nationality: str = Field(default="Togolaise", description="Nationalité du patient")
    marital_status: Literal["U", "M", "D", "W", "S"] | None = Field(
        default=None, description="Statut matrimonial"
    )
    ethnic_group: str | None = Field(default=None, description="Groupe ethno-linguistique")
    residence_district_code: str | None = Field(default=None, description="District de résidence")
    residence_region_code: str | None = Field(default=None, description="Région de résidence")
    created_at: datetime | None = Field(
        default=None, description="Horodatage de création du dossier source"
    )

    @field_validator("birth_date", mode="before")
    @classmethod
    def _parse_birth_date(cls, v: Any) -> Any:
        if isinstance(v, str):
            # date.fromisoformat strictly parses YYYY-MM-DD, rejecting formats like 25/09/2003
            return date.fromisoformat(v)
        if isinstance(v, datetime):
            return v.date()
        return v

    @field_validator("birth_date")
    @classmethod
    def _validate_birth_date_not_future(cls, v: date) -> date:
        if v > date.today():
            raise ValueError(f"La date de naissance ne peut pas être dans le futur : {v}")
        return v

    @field_validator("created_at", mode="before")
    @classmethod
    def _parse_created_at(cls, v: Any) -> Any:
        if isinstance(v, str):
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt
        if isinstance(v, datetime) and v.tzinfo is None:
            return v.replace(tzinfo=UTC)
        return v

    @field_validator("mpi_id")
    @classmethod
    def _validate_mpi_id(cls, v: str) -> str:
        if not v.startswith("TG-MPI-"):
            raise ValueError(f"mpi_id doit impérativement commencer par 'TG-MPI-', reçu : {v!r}")
        if len(v) < 15:
            raise ValueError(f"mpi_id trop court pour un identifiant maître : {v!r}")
        return v

    @field_validator("nni")
    @classmethod
    def _validate_nni(cls, v: str) -> str:
        if not v.startswith("TG-NNI-"):
            raise ValueError(f"nni doit impérativement commencer par 'TG-NNI-', reçu : {v!r}")
        return v


# Alias bilingues et de commodité
Patient = CanonicalPatient
