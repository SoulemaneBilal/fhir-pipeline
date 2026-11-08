"""Entités métiers du Modèle Canonique sous Pydantic v2 strict."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from typing import Any, Literal, Self

from pydantic import Field, ValidationInfo, field_validator, model_validator

from src.canonical_model.base import CanonicalBaseModel

# ==============================================================================
# Entité 1 : CanonicalPatient (Patient)
# ==============================================================================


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


Patient = CanonicalPatient


# ==============================================================================
# Entité 2 : CanonicalFacility (Structure)
# ==============================================================================


class CanonicalFacility(CanonicalBaseModel):
    """Entité Structure Canonique représentant une formation sanitaire de la pyramide togolaise."""

    facility_id: str = Field(..., min_length=1, description="UUID v5 de la structure de soins")
    facility_code: str | None = Field(default=None, description="Code officiel FOSA TG-FAC-XXX")
    name: str = Field(..., min_length=1, description="Nom officiel de la structure")
    normalized_name: str | None = Field(default=None, description="Nom normalisé en minuscules")
    category: Literal["CHU", "CHR", "CHP", "CMS", "USP", "Hospital"] = Field(
        ..., description="Catégorie opérationnelle de l'établissement"
    )
    pyramid_level: int = Field(..., ge=1, le=4, description="Échelon sanitaire 1 à 4")
    district_code: str = Field(..., min_length=1, description="Code officiel du district sanitaire")
    district_name: str | None = Field(default=None, description="Nom lisible du district")
    region_code: str = Field(..., min_length=1, description="Code officiel de région sanitaire")
    region_name: str | None = Field(default=None, description="Libellé de la région sanitaire")
    country_code: Literal["TG"] = Field(default="TG", description="Code ISO pays Togo")
    country_name: Literal["Togo"] = Field(default="Togo", description="Nom officiel du pays")
    parent_id: str | None = Field(default=None, description="UUID v5 de la structure parente")
    is_active: bool = Field(default=True, description="Statut opérationnel actif")
    latitude: float | None = Field(
        default=None, ge=-90.0, le=90.0, description="Latitude décimale WGS84"
    )
    longitude: float | None = Field(
        default=None, ge=-180.0, le=180.0, description="Longitude décimale WGS84"
    )

    @property
    def facility_name(self) -> str:
        return self.name

    @property
    def facility_type(self) -> str:
        return self.category

    @property
    def region(self) -> str:
        return self.region_code

    @property
    def district(self) -> str:
        return self.district_code

    @model_validator(mode="before")
    @classmethod
    def _remap_facility_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        # Remap facility_name -> name
        if "name" not in d and "facility_name" in d:
            d["name"] = d.pop("facility_name")
        elif "facility_name" in d and "name" in d:
            d.pop("facility_name")

        # Remap facility_type -> category
        if "category" not in d and "facility_type" in d:
            d["category"] = d.pop("facility_type")
        elif "facility_type" in d and "category" in d:
            d.pop("facility_type")

        # Remap region -> region_code
        if "region_code" not in d and "region" in d:
            d["region_code"] = d.pop("region")
        elif "region" in d and "region_code" in d:
            d.pop("region")

        # Remap district -> district_code
        if "district_code" not in d and "district" in d:
            d["district_code"] = d.pop("district")
        elif "district" in d and "district_code" in d:
            d.pop("district")

        # Dérivation automatique de pyramid_level si non fourni
        if "pyramid_level" not in d or d["pyramid_level"] is None:
            cat = d.get("category")
            mapping = {"CHU": 4, "CHR": 3, "CHP": 2, "Hospital": 2, "CMS": 1, "USP": 1}
            if cat in mapping:
                d["pyramid_level"] = mapping[cat]

        return d


Structure = CanonicalFacility


# ==============================================================================
# Entité 3 : CanonicalEncounter (Consultation)
# ==============================================================================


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


Consultation = CanonicalEncounter


# ==============================================================================
# Entité 4 : CanonicalCondition (Diagnostic)
# ==============================================================================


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


Diagnostic = CanonicalCondition


# ==============================================================================
# Entité 5 : CanonicalObservation (Examen / Observation)
# ==============================================================================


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


Examen = CanonicalObservation
Observation = CanonicalObservation


# ==============================================================================
# Entité 6 : CanonicalMedication (Médicament)
# ==============================================================================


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


Medicament = CanonicalMedication
Médicament = CanonicalMedication


# ==============================================================================
# Entité 7 : CanonicalImmunization (Vaccination)
# ==============================================================================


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


Vaccination = CanonicalImmunization


# ==============================================================================
# Entité 8 : CanonicalPregnancy (Grossesse)
# ==============================================================================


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


Grossesse = CanonicalPregnancy


# ==============================================================================
# Entité 9 : CanonicalAggregateIndicator (IndicateurAgrege)
# ==============================================================================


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


IndicateurAgrege = CanonicalAggregateIndicator
IndicateurAgrégé = CanonicalAggregateIndicator
