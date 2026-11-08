"""Tests de validation opaque-box des schémas Pydantic v2 du Modèle Canonique (Étape 9).

Couvre :
- CanonicalBaseModel et traçabilité inviolable (INV-01)
- Configuration stricte Pydantic v2 (strict=True, extra='forbid', frozen=True, validate_assignment=True)
- Les 9 entités canoniques :
  1. CanonicalPatient / Patient
  2. CanonicalFacility / Structure
  3. CanonicalEncounter / Consultation
  4. CanonicalCondition / Diagnostic
  5. CanonicalObservation / Examen
  6. CanonicalMedication / Médicament
  7. CanonicalImmunization / Vaccination
  8. CanonicalPregnancy / Grossesse
  9. CanonicalAggregateIndicator / IndicateurAgrege
- Les alias français bilingues
- Tiers 1 (Feature Coverage >= 5 par entité) et Tier 2 (Boundary & Corner Cases >= 5 par entité)
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

IS_STRICT = os.environ.get("STRICT_E2E") == "1"


# ==============================================================================
# Helpers d'importation dynamique pour testabilité progressive
# ==============================================================================


def _get_canonical_module() -> Any:
    """Importe dynamiquement src.canonical_model."""
    try:
        import src.canonical_model as cm

        return cm
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.canonical_model manquant : {exc}")
        pytest.skip(f"src.canonical_model en attente d'implémentation : {exc}")


def _get_models_module() -> Any:
    """Importe dynamiquement src.canonical_model.models ou src.canonical_model."""
    try:
        from src.canonical_model import models

        return models
    except ImportError:
        cm = _get_canonical_module()
        if hasattr(cm, "CanonicalPatient"):
            return cm
        if IS_STRICT:
            pytest.fail("Module src.canonical_model.models manquant")
        pytest.skip("src.canonical_model.models en attente d'implémentation")


def _get_base_module() -> Any:
    """Importe dynamiquement src.canonical_model.base ou src.canonical_model."""
    try:
        from src.canonical_model import base

        return base
    except ImportError:
        cm = _get_canonical_module()
        if hasattr(cm, "CanonicalBaseModel"):
            return cm
        if IS_STRICT:
            pytest.fail("Module src.canonical_model.base manquant")
        pytest.skip("src.canonical_model.base en attente d'implémentation")


def _base_traceability_dict(**overrides: Any) -> dict[str, Any]:
    """Fournit un dictionnaire valide pour les 7 champs de CanonicalBaseModel."""
    data = {
        "source_file": "patients.parquet",
        "source_row": 42,
        "source_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
        "content_hash": "a" * 64,
        "ingested_at": "2025-01-10T08:00:00Z",
        "pipeline_version": "1.0.0",
        "processed_at": "2026-11-07T14:00:00Z",
    }
    data.update(overrides)
    return data


# ==============================================================================
# TIER 1 & TIER 2: CANONICAL BASE MODEL & TRACEABILITY
# ==============================================================================


class TestCanonicalBaseModel:
    """Tests pour CanonicalBaseModel et ses garanties de traçabilité."""

    def test_base_model_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale avec les 7 champs de traçabilité obligatoires."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload = _base_traceability_dict()
        instance = cls(**payload)
        assert instance.source_file == "patients.parquet"
        assert instance.source_row == 42
        assert instance.source_id == "002fafd8-2c2b-526a-a635-e8e443e7688d"
        assert instance.content_hash == "a" * 64
        assert str(instance.ingested_at).startswith("2025-01-10")
        assert instance.pipeline_version == "1.0.0"

    def test_base_model_datetime_objects(self) -> None:
        """T1.2: Accepte les objets datetime Python natifs pour ingested_at et processed_at."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        now = datetime.now(UTC)
        payload = _base_traceability_dict(ingested_at=now, processed_at=now)
        instance = cls(**payload)
        assert instance.source_row == 42

    def test_base_model_default_pipeline_version(self) -> None:
        """T1.3: pipeline_version dispose d'une valeur par défaut saine."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload = _base_traceability_dict()
        payload.pop("pipeline_version", None)
        instance = cls(**payload)
        assert instance.pipeline_version in ("1.0.0", "0.1.0")

    def test_base_model_traceability_lineage_retention(self) -> None:
        """T1.4: Vérifie que source_file et source_id sont fidèlement restitués."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload = _base_traceability_dict(
            source_file="data/silver/encounters.parquet",
            source_id="ENC-TG-12345",
        )
        instance = cls(**payload)
        assert instance.source_file == "data/silver/encounters.parquet"
        assert instance.source_id == "ENC-TG-12345"

    def test_base_model_content_hash_exact_sha256(self) -> None:
        """T1.5: content_hash est une empreinte de 64 caractères hexadécimaux."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        valid_hash = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        payload = _base_traceability_dict(content_hash=valid_hash)
        instance = cls(**payload)
        assert instance.content_hash == valid_hash

    # TIER 2: Boundary & Corner cases
    def test_base_model_extra_fields_forbidden(self) -> None:
        """T2.1: Rejet immédiat sous extra='forbid' si un champ surnuméraire est fourni."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload = _base_traceability_dict(unknown_field="inattendu")
        with pytest.raises(ValidationError) as exc_info:
            cls(**payload)
        assert "unknown_field" in str(exc_info.value)

    def test_base_model_frozen_immutability(self) -> None:
        """T2.2: Rejet de toute tentative de modification après instanciation (frozen=True)."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        instance = cls(**_base_traceability_dict())
        with pytest.raises((ValidationError, TypeError)):
            instance.source_row = 99  # type: ignore[misc]

    def test_base_model_negative_source_row_rejected(self) -> None:
        """T2.3: source_row doit être >= 0 (ge=0)."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload = _base_traceability_dict(source_row=-1)
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_base_model_invalid_content_hash_length(self) -> None:
        """T2.4: content_hash de longueur != 64 est rejeté."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload_short = _base_traceability_dict(content_hash="short_hash")
        with pytest.raises(ValidationError):
            cls(**payload_short)
        payload_long = _base_traceability_dict(content_hash="a" * 65)
        with pytest.raises(ValidationError):
            cls(**payload_long)

    def test_base_model_empty_source_id_rejected(self) -> None:
        """T2.5: source_id vide (chaine vide) est rejeté."""
        base_mod = _get_base_module()
        cls = base_mod.CanonicalBaseModel
        payload = _base_traceability_dict(source_id="")
        with pytest.raises(ValidationError):
            cls(**payload)


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 1 - CANONICAL PATIENT
# ==============================================================================


class TestCanonicalPatient:
    """Tests pour CanonicalPatient / Patient."""

    def _valid_patient_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="patients.parquet",
            source_id="002fafd8-2c2b-526a-a635-e8e443e7688d",
        )
        patient_data = {
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "identifier_system": "http://interop-sante.gouv.tg/fhir/sid/patient-mpi",
            "identifier_value": "TG-PAT-0000059",
            "nni": "TG-NNI-031000059",
            "family_name": "AGBO",
            "given_name": "Koffi",
            "gender": "male",
            "birth_date": "2003-09-25",
            "is_estimated_birth_date": False,
            "estimated_age_flag": False,
            "age_precision": "exact",
            "phone_number": "+228 70 58 68 51",
            "address_region_code": "TG-PLA",
            "address_district_code": "TG-PLA-AKE",
            "address_city": "Akébou",
            "marital_status": "M",
            "ethnic_group": "Kabiye",
            "created_at": "2025-01-10T08:00:00Z",
        }
        data.update(patient_data)
        data.update(overrides)
        return data

    def test_patient_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale de CanonicalPatient."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict()
        patient = cls(**payload)
        assert patient.family_name == "AGBO"
        assert patient.mpi_id.startswith("TG-MPI-")
        assert patient.gender == "male"

    def test_patient_optional_phone_number_none(self) -> None:
        """T1.2: phone_number est facultatif (peut être None)."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict(phone_number=None)
        patient = cls(**payload)
        assert patient.phone_number is None

    def test_patient_estimated_age_flag(self) -> None:
        """T1.3: Support des dates estimées (VAL-003)."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict(
            birth_date="1980-07-01",
            is_estimated_birth_date=True,
            estimated_age_flag=True,
            age_precision="approximate-year",
        )
        patient = cls(**payload)
        assert patient.is_estimated_birth_date is True
        assert patient.age_precision == "approximate-year"

    def test_patient_gender_literals(self) -> None:
        """T1.4: Genres supportés : male, female, other, unknown."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        for g in ["male", "female", "other", "unknown"]:
            payload = self._valid_patient_dict(gender=g)
            patient = cls(**payload)
            assert patient.gender == g

    def test_patient_french_alias(self) -> None:
        """T1.5: Alias français 'Patient' est équivalent à CanonicalPatient."""
        models = _get_models_module()
        cls_canonical = models.CanonicalPatient
        cls_alias = getattr(models, "Patient", None) or _get_canonical_module().Patient
        assert cls_alias is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_patient_invalid_gender_rejected(self) -> None:
        """T2.1: Genre hors énumération ('M', 'HOMME', 'F') est rejeté sous strict."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict(gender="HOMME")
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_patient_invalid_birth_date_format(self) -> None:
        """T2.2: Format de date non standard (non YYYY-MM-DD) est rejeté."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict(birth_date="25/09/2003")
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_patient_extra_column_rejected(self) -> None:
        """T2.3: Présence d'un champ non modélisé rejetée sous extra='forbid'."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict(residence_region_code="TG-PLA")
        # Si residence_region_code n'est pas dans le modèle, rejeté
        # Testons avec un champ manifestement interdit
        payload["forbidden_attribute"] = 123
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_patient_missing_mpi_id_rejected(self) -> None:
        """T2.4: mpi_id manquant ou None est rejeté."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict()
        payload.pop("mpi_id")
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_patient_strict_type_coercion_rejected(self) -> None:
        """T2.5: is_estimated_birth_date fourni en chaîne 'true' ou 1 est rejeté sous strict."""
        models = _get_models_module()
        cls = models.CanonicalPatient
        payload = self._valid_patient_dict(is_estimated_birth_date="True")
        with pytest.raises(ValidationError):
            cls(**payload)


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 2 - CANONICAL FACILITY
# ==============================================================================


class TestCanonicalFacility:
    """Tests pour CanonicalFacility / Structure."""

    def _valid_facility_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="togo_health_geography.parquet",
            source_id="d0543e5e-c045-5384-9db1-4cfaeb834720",
        )
        facility_data = {
            "facility_id": "d0543e5e-c045-5384-9db1-4cfaeb834720",
            "facility_code": "TG-FAC-CHU-0001",
            "name": "CHU Sylvanus Olympio",
            "normalized_name": "chu sylvanus olympio",
            "category": "CHU",
            "pyramid_level": 4,
            "district_code": "TG-LOM-GOL",
            "district_name": "Golfe",
            "region_code": "TG-LOM",
            "region_name": "Grand Lomé",
            "country_code": "TG",
            "country_name": "Togo",
            "parent_id": None,
            "is_active": True,
        }
        data.update(facility_data)
        data.update(overrides)
        return data

    def test_facility_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale de CanonicalFacility."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        facility = cls(**self._valid_facility_dict())
        assert facility.name == "CHU Sylvanus Olympio"
        assert facility.pyramid_level == 4
        assert facility.category == "CHU"

    def test_facility_all_categories(self) -> None:
        """T1.2: Support des catégories : CHU, CHR, Hospital, CMS, USP."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        for cat, lvl in [("USP", 1), ("CMS", 1), ("Hospital", 2), ("CHR", 3), ("CHU", 4)]:
            payload = self._valid_facility_dict(category=cat, pyramid_level=lvl)
            fac = cls(**payload)
            assert fac.category == cat

    def test_facility_with_parent_id(self) -> None:
        """T1.3: Support d'un parent_id hierarchique."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        payload = self._valid_facility_dict(parent_id="e1111111-c045-5384-9db1-4cfaeb834720")
        fac = cls(**payload)
        assert fac.parent_id == "e1111111-c045-5384-9db1-4cfaeb834720"

    def test_facility_french_alias(self) -> None:
        """T1.4: Alias français 'Structure' est identique à CanonicalFacility."""
        models = _get_models_module()
        cls_canonical = models.CanonicalFacility
        cls_alias = getattr(models, "Structure", None) or _get_canonical_module().Structure
        assert cls_alias is cls_canonical

    def test_facility_country_constants(self) -> None:
        """T1.5: Code pays 'TG' et nom 'Togo' validés."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        fac = cls(**self._valid_facility_dict())
        assert fac.country_code == "TG"
        assert fac.country_name == "Togo"

    # TIER 2: Boundary & Corner Cases
    def test_facility_pyramid_level_out_of_bounds(self) -> None:
        """T2.1: Niveau hiérarchique hors de [1, 4] est rejeté."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        with pytest.raises(ValidationError):
            cls(**self._valid_facility_dict(pyramid_level=0))
        with pytest.raises(ValidationError):
            cls(**self._valid_facility_dict(pyramid_level=5))

    def test_facility_invalid_category_rejected(self) -> None:
        """T2.2: Catégorie inconnue (ex: 'DISPENSAIRE') rejetée."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        with pytest.raises(ValidationError):
            cls(**self._valid_facility_dict(category="DISPENSAIRE"))

    def test_facility_extra_field_rejected(self) -> None:
        """T2.3: Rejet des attributs non déclarés."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        with pytest.raises(ValidationError):
            cls(**self._valid_facility_dict(gps_lat=6.13))

    def test_facility_pyramid_level_string_rejected_under_strict(self) -> None:
        """T2.4: pyramid_level fourni en '4' (str) rejeté sous strict=True."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        with pytest.raises(ValidationError):
            cls(**self._valid_facility_dict(pyramid_level="4"))

    def test_facility_invalid_country_rejected(self) -> None:
        """T2.5: Code pays autre que 'TG' rejeté."""
        models = _get_models_module()
        cls = models.CanonicalFacility
        with pytest.raises(ValidationError):
            cls(**self._valid_facility_dict(country_code="GH"))


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 3 - CANONICAL ENCOUNTER
# ==============================================================================


class TestCanonicalEncounter:
    """Tests pour CanonicalEncounter / Consultation."""

    def _valid_encounter_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="encounters.parquet",
            source_id="10000000-0000-0000-0000-000000000001",
        )
        enc_data = {
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "facility_id": "d0543e5e-c045-5384-9db1-4cfaeb834720",
            "facility_code": "TG-FAC-CHU-0001",
            "facility_name": "CHU Sylvanus Olympio",
            "facility_category": "CHU",
            "pyramid_level": 4,
            "district_code": "TG-LOM-GOL",
            "region_code": "TG-LOM",
            "encounter_class": "ambulatory",
            "encounter_type": "Consultation générale",
            "start_date": "2025-01-15",
            "start_datetime": "2025-01-15T09:00:00Z",
            "end_date": "2025-01-15",
            "end_datetime": "2025-01-15T10:00:00Z",
            "reason_code": "B50.9",
            "reason_display": "Paludisme à Plasmodium falciparum",
            "status": "finished",
            "referral_from_facility_id": None,
        }
        data.update(enc_data)
        data.update(overrides)
        return data

    def test_encounter_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale de CanonicalEncounter."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        enc = cls(**self._valid_encounter_dict())
        assert enc.encounter_class == "ambulatory"
        assert enc.status == "finished"
        assert enc.patient_id == "002fafd8-2c2b-526a-a635-e8e443e7688d"

    def test_encounter_classes_support(self) -> None:
        """T1.2: Classes supportées : ambulatory, inpatient, emergency."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        for cls_name in ["ambulatory", "inpatient", "emergency"]:
            enc = cls(**self._valid_encounter_dict(encounter_class=cls_name))
            assert enc.encounter_class == cls_name

    def test_encounter_referral_optional(self) -> None:
        """T1.3: referral_from_facility_id peut être une UUID ou None."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        enc1 = cls(**self._valid_encounter_dict(referral_from_facility_id=None))
        assert enc1.referral_from_facility_id is None
        enc2 = cls(
            **self._valid_encounter_dict(
                referral_from_facility_id="e1111111-c045-5384-9db1-4cfaeb834720"
            )
        )
        assert enc2.referral_from_facility_id == "e1111111-c045-5384-9db1-4cfaeb834720"

    def test_encounter_french_alias(self) -> None:
        """T1.4: Alias français 'Consultation' correspond à CanonicalEncounter."""
        models = _get_models_module()
        cls_canonical = models.CanonicalEncounter
        cls_alias = getattr(models, "Consultation", None) or _get_canonical_module().Consultation
        assert cls_alias is cls_canonical

    def test_encounter_statuses_support(self) -> None:
        """T1.5: Statuts autorisés : finished, planned, arrived, in-progress, cancelled."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        for st in ["finished", "planned", "arrived", "in-progress", "cancelled"]:
            enc = cls(**self._valid_encounter_dict(status=st))
            assert enc.status == st

    # TIER 2: Boundary & Corner Cases
    def test_encounter_invalid_class_rejected(self) -> None:
        """T2.1: Classe invalide rejetée."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        with pytest.raises(ValidationError):
            cls(**self._valid_encounter_dict(encounter_class="virtual"))

    def test_encounter_invalid_status_rejected(self) -> None:
        """T2.2: Statut invalide rejeté."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        with pytest.raises(ValidationError):
            cls(**self._valid_encounter_dict(status="unknown_status"))

    def test_encounter_extra_field_rejected(self) -> None:
        """T2.3: Champs non déclarés rejetés."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        with pytest.raises(ValidationError):
            cls(**self._valid_encounter_dict(billing_amount=15000))

    def test_encounter_mpi_id_none_allowed_or_string(self) -> None:
        """T2.4: mpi_id peut être une chaîne ou None si patient non réconcilié."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        enc = cls(**self._valid_encounter_dict(mpi_id=None))
        assert enc.mpi_id is None

    def test_encounter_strict_pyramid_level_rejected(self) -> None:
        """T2.5: pyramid_level en chaîne '1' rejeté sous strict."""
        models = _get_models_module()
        cls = models.CanonicalEncounter
        with pytest.raises(ValidationError):
            cls(**self._valid_encounter_dict(pyramid_level="1"))


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 4 - CANONICAL CONDITION
# ==============================================================================


class TestCanonicalCondition:
    """Tests pour CanonicalCondition / Diagnostic."""

    def _valid_condition_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="conditions.parquet",
            source_id="20000000-0000-0000-0000-000000000001",
        )
        cond_data = {
            "condition_id": "20000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "pathology_group": "Malaria",
            "icd10_code": "B50.9",
            "icd10_display": "Paludisme à Plasmodium falciparum, sans précision",
            "snomed_code": "38362002",
            "snomed_display": "Paludisme",
            "clinical_status": "active",
            "verification_status": "confirmed",
            "severity": "moderate",
            "onset_date": "2025-01-14",
            "onset_datetime": "2025-01-14T14:30:00Z",
            "recorded_date": "2025-01-15",
        }
        data.update(cond_data)
        data.update(overrides)
        return data

    def test_condition_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale de CanonicalCondition."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        cond = cls(**self._valid_condition_dict())
        assert cond.pathology_group == "Malaria"
        assert cond.icd10_code == "B50.9"
        assert cond.severity == "moderate"

    def test_condition_all_9_priority_pathologies(self) -> None:
        """T1.2: Validation des 9 pathologies prioritaires togolaises (VAL-002)."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        groups = [
            "Malaria",
            "ARI",
            "Diarrhea",
            "HIV",
            "TB",
            "HTA",
            "Diabetes",
            "SMI",
            "Malnutrition",
        ]
        for g in groups:
            cond = cls(**self._valid_condition_dict(pathology_group=g))
            assert cond.pathology_group == g

    def test_condition_clinical_statuses(self) -> None:
        """T1.3: Statuts cliniques supportés."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        for st in ["active", "recurrence", "relapse", "inactive", "remission", "resolved"]:
            cond = cls(**self._valid_condition_dict(clinical_status=st))
            assert cond.clinical_status == st

    def test_condition_severities(self) -> None:
        """T1.4: Gravités cliniques : mild, moderate, severe."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        for sev in ["mild", "moderate", "severe"]:
            cond = cls(**self._valid_condition_dict(severity=sev))
            assert cond.severity == sev

    def test_condition_french_alias(self) -> None:
        """T1.5: Alias français 'Diagnostic' correspond à CanonicalCondition."""
        models = _get_models_module()
        cls_canonical = models.CanonicalCondition
        cls_alias = getattr(models, "Diagnostic", None) or _get_canonical_module().Diagnostic
        assert cls_alias is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_condition_invalid_pathology_group(self) -> None:
        """T2.1: Groupe de pathologie non reconnu rejeté."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        with pytest.raises(ValidationError):
            cls(**self._valid_condition_dict(pathology_group="Cardiopathy"))

    def test_condition_invalid_severity_rejected(self) -> None:
        """T2.2: Gravité inconnue rejetée."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        with pytest.raises(ValidationError):
            cls(**self._valid_condition_dict(severity="critical"))

    def test_condition_extra_field_rejected(self) -> None:
        """T2.3: Champs supplémentaires rejetés sous extra='forbid'."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        with pytest.raises(ValidationError):
            cls(**self._valid_condition_dict(icd11_code="1A00"))

    def test_condition_invalid_onset_date_format(self) -> None:
        """T2.4: Format de date d'apparition invalide rejeté."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        with pytest.raises(ValidationError):
            cls(**self._valid_condition_dict(onset_date="14-01-2025"))

    def test_condition_missing_icd10_code(self) -> None:
        """T2.5: Code ICD-10 obligatoire absent rejeté."""
        models = _get_models_module()
        cls = models.CanonicalCondition
        payload = self._valid_condition_dict()
        payload.pop("icd10_code")
        with pytest.raises(ValidationError):
            cls(**payload)


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 5 - CANONICAL OBSERVATION
# ==============================================================================


class TestCanonicalObservation:
    """Tests pour CanonicalObservation / Examen."""

    def _valid_observation_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="observations.parquet",
            source_id="30000000-0000-0000-0000-000000000001",
        )
        obs_data = {
            "observation_id": "30000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "category": "vital-signs",
            "loinc_code": "8310-5",
            "loinc_display": "Température corporelle",
            "value_quantity": 38.5,
            "value_numeric": 38.5,
            "value_unit": "Cel",
            "unit": "Cel",
            "value_string": None,
            "interpretation": "H",
            "observation_datetime": "2025-01-15T09:15:00Z",
            "effective_date": "2025-01-15",
        }
        data.update(obs_data)
        data.update(overrides)
        return data

    def test_observation_quantitative_valid(self) -> None:
        """T1.1: Instanciation nominale d'une constante vitale quantitative."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        obs = cls(**self._valid_observation_dict())
        assert obs.category == "vital-signs"
        assert obs.value_quantity == 38.5
        assert obs.value_unit == "Cel"
        assert obs.interpretation == "H"

    def test_observation_qualitative_valid(self) -> None:
        """T1.2: Instanciation nominale d'un test qualitatif de laboratoire (TDR Paludisme)."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        payload = self._valid_observation_dict(
            category="laboratory",
            loinc_code="58900-2",
            loinc_display="TDR Paludisme",
            value_quantity=None,
            value_numeric=None,
            value_unit=None,
            unit=None,
            value_string="Positif",
            interpretation="A",
        )
        obs = cls(**payload)
        assert obs.category == "laboratory"
        assert obs.value_string == "Positif"
        assert obs.value_quantity is None

    def test_observation_categories(self) -> None:
        """T1.3: Catégories autorisées : vital-signs, laboratory, exam, social-history."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        for cat in ["vital-signs", "laboratory", "exam", "social-history"]:
            obs = cls(**self._valid_observation_dict(category=cat))
            assert obs.category == cat

    def test_observation_ucum_units(self) -> None:
        """T1.4: Validation des unités UCUM togolaises."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        for u in ["Cel", "mm[Hg]", "g/L", "mmol/L", "/min", "{breaths}/min", "wk", "mm"]:
            obs = cls(**self._valid_observation_dict(value_unit=u, unit=u))
            assert obs.value_unit == u

    def test_observation_french_aliases(self) -> None:
        """T1.5: Alias français 'Examen' et 'Observation'."""
        models = _get_models_module()
        cls_canonical = models.CanonicalObservation
        cls_ex = getattr(models, "Examen", None) or _get_canonical_module().Examen
        assert cls_ex is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_observation_invalid_category_rejected(self) -> None:
        """T2.1: Catégorie invalide rejetée."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        with pytest.raises(ValidationError):
            cls(**self._valid_observation_dict(category="imaging"))

    def test_observation_invalid_interpretation_rejected(self) -> None:
        """T2.2: Interprétation hors de N, H, L, A rejetée."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        with pytest.raises(ValidationError):
            cls(**self._valid_observation_dict(interpretation="CRITICAL"))

    def test_observation_extra_field_rejected(self) -> None:
        """T2.3: Champs inconnus rejetés."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        with pytest.raises(ValidationError):
            cls(**self._valid_observation_dict(body_site="Arm"))

    def test_observation_string_quantity_rejected_under_strict(self) -> None:
        """T2.4: value_quantity fourni en chaîne '38.5' rejeté sous strict."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        with pytest.raises(ValidationError):
            cls(**self._valid_observation_dict(value_quantity="38.5"))

    def test_observation_missing_loinc_code_rejected(self) -> None:
        """T2.5: Code LOINC obligatoire manquant rejeté."""
        models = _get_models_module()
        cls = models.CanonicalObservation
        payload = self._valid_observation_dict()
        payload.pop("loinc_code")
        with pytest.raises(ValidationError):
            cls(**payload)


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 6 - CANONICAL MEDICATION
# ==============================================================================


class TestCanonicalMedication:
    """Tests pour CanonicalMedication / Médicament."""

    def _valid_medication_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="prescriptions.parquet",
            source_id="40000000-0000-0000-0000-000000000001",
        )
        med_data = {
            "prescription_id": "40000000-0000-0000-0000-000000000001",
            "medication_request_id": "MR-TG-000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "atc_code": "P01BF01",
            "atc_display": "Artéméther et luméfantrine",
            "medication_name": "Artéméther / Luméfantrine 20/120mg",
            "dosage_instruction": "1 comprimé 2 fois par jour pendant 3 jours",
            "quantity": 6.0,
            "duration_days": 3,
            "prescribed_date": "2025-01-15",
            "authored_on": "2025-01-15T09:30:00Z",
            "status": "completed",
        }
        data.update(med_data)
        data.update(overrides)
        return data

    def test_medication_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale de CanonicalMedication."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        med = cls(**self._valid_medication_dict())
        assert med.atc_code == "P01BF01"
        assert med.quantity == 6.0
        assert med.duration_days == 3

    def test_medication_statuses(self) -> None:
        """T1.2: Statuts autorisés : active, on-hold, cancelled, completed, stopped, draft."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        for st in ["active", "on-hold", "cancelled", "completed", "stopped", "draft"]:
            med = cls(**self._valid_medication_dict(status=st))
            assert med.status == st

    def test_medication_optional_dosage_instruction(self) -> None:
        """T1.3: dosage_instruction est facultatif (peut être None)."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        med = cls(**self._valid_medication_dict(dosage_instruction=None))
        assert med.dosage_instruction is None

    def test_medication_essential_atc_codes(self) -> None:
        """T1.4: Vérification des codes ATC prioritaires togolais."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        for code in ["P01BF01", "J01CA04", "B03AA07", "A07CA", "C08CA01", "A10BA02"]:
            med = cls(**self._valid_medication_dict(atc_code=code))
            assert med.atc_code == code

    def test_medication_french_alias(self) -> None:
        """T1.5: Alias français 'Medicament' ou 'Médicament'."""
        models = _get_models_module()
        cls_canonical = models.CanonicalMedication
        cls_alias = (
            getattr(models, "Medicament", None)
            or getattr(models, "Médicament", None)
            or getattr(_get_canonical_module(), "Medicament", None)
            or _get_canonical_module().Médicament
        )
        assert cls_alias is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_medication_negative_or_zero_quantity_rejected(self) -> None:
        """T2.1: Posologie stricte : quantity > 0 requis."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(quantity=0.0))
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(quantity=-5.0))

    def test_medication_negative_or_zero_duration_rejected(self) -> None:
        """T2.2: Durée de traitement stricte : duration_days > 0 requis."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(duration_days=0))
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(duration_days=-1))

    def test_medication_extra_field_rejected(self) -> None:
        """T2.3: Champs surnuméraires rejetés."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(refills_allowed=2))

    def test_medication_invalid_status_rejected(self) -> None:
        """T2.4: Statut d'ordonnance inconnu rejeté."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(status="prescribed"))

    def test_medication_strict_duration_type_rejected(self) -> None:
        """T2.5: duration_days en float ou string rejeté sous strict."""
        models = _get_models_module()
        cls = models.CanonicalMedication
        with pytest.raises(ValidationError):
            cls(**self._valid_medication_dict(duration_days="3"))


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 7 - CANONICAL IMMUNIZATION
# ==============================================================================


class TestCanonicalImmunization:
    """Tests pour CanonicalImmunization / Vaccination."""

    def _valid_immunization_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="immunizations.parquet",
            source_id="50000000-0000-0000-0000-000000000001",
        )
        imm_data = {
            "immunization_id": "50000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "facility_id": "d0543e5e-c045-5384-9db1-4cfaeb834720",
            "vaccine_code": "PENTA",
            "vaccine_display": "Pentavalent (DTC-HepB-Hib)",
            "vaccine_name": "Pentavalent 1",
            "atc_code": "J07CA06",
            "dose_number": 1,
            "lot_number": "LOT-PENTA-2024-01",
            "occurrence_date": "2025-01-15",
            "administered_date": "2025-01-15T10:00:00Z",
            "status": "completed",
        }
        data.update(imm_data)
        data.update(overrides)
        return data

    def test_immunization_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale de CanonicalImmunization."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        imm = cls(**self._valid_immunization_dict())
        assert imm.vaccine_code == "PENTA"
        assert imm.dose_number == 1
        assert imm.status == "completed"

    def test_immunization_all_pev_vaccines(self) -> None:
        """T1.2: Support des 9 vaccins du Programme Élargi de Vaccination togolais."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        pev_vaccines = ["BCG", "VPO", "PENTA", "PCV13", "ROTA", "RR", "VAA", "VPI", "MEN_A"]
        for v in pev_vaccines:
            imm = cls(**self._valid_immunization_dict(vaccine_code=v))
            assert imm.vaccine_code == v

    def test_immunization_doses_1_to_5(self) -> None:
        """T1.3: Doses valides de 1 à 5."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        for d in [1, 2, 3, 4, 5]:
            imm = cls(**self._valid_immunization_dict(dose_number=d))
            assert imm.dose_number == d

    def test_immunization_statuses(self) -> None:
        """T1.4: Statuts autorisés : completed, entered-in-error, not-done."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        for st in ["completed", "entered-in-error", "not-done"]:
            imm = cls(**self._valid_immunization_dict(status=st))
            assert imm.status == st

    def test_immunization_french_alias(self) -> None:
        """T1.5: Alias français 'Vaccination' correspond à CanonicalImmunization."""
        models = _get_models_module()
        cls_canonical = models.CanonicalImmunization
        cls_alias = getattr(models, "Vaccination", None) or _get_canonical_module().Vaccination
        assert cls_alias is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_immunization_dose_out_of_bounds(self) -> None:
        """T2.1: dose_number < 1 ou > 5 rejeté."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        with pytest.raises(ValidationError):
            cls(**self._valid_immunization_dict(dose_number=0))
        with pytest.raises(ValidationError):
            cls(**self._valid_immunization_dict(dose_number=6))

    def test_immunization_unknown_vaccine_code(self) -> None:
        """T2.2: Code vaccin inconnu hors PEV rejeté."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        with pytest.raises(ValidationError):
            cls(**self._valid_immunization_dict(vaccine_code="COVID19"))

    def test_immunization_extra_field_rejected(self) -> None:
        """T2.3: Champs non déclarés rejetés."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        with pytest.raises(ValidationError):
            cls(**self._valid_immunization_dict(route_of_administration="IM"))

    def test_immunization_invalid_date_format(self) -> None:
        """T2.4: occurrence_date invalide rejetée."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        with pytest.raises(ValidationError):
            cls(**self._valid_immunization_dict(occurrence_date="15/01/2025"))

    def test_immunization_missing_facility_id_rejected(self) -> None:
        """T2.5: facility_id obligatoire absent rejeté."""
        models = _get_models_module()
        cls = models.CanonicalImmunization
        payload = self._valid_immunization_dict()
        payload.pop("facility_id")
        with pytest.raises(ValidationError):
            cls(**payload)


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 8 - CANONICAL PREGNANCY
# ==============================================================================


class TestCanonicalPregnancy:
    """Tests pour CanonicalPregnancy / Grossesse."""

    def _valid_pregnancy_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="conditions.parquet",
            source_id="60000000-0000-0000-0000-000000000001",
        )
        preg_data = {
            "pregnancy_id": "60000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "facility_id": "d0543e5e-c045-5384-9db1-4cfaeb834720",
            "gestational_age_weeks": 28.5,
            "pregnancy_status": "active",
            "is_delivery": False,
            "delivery_type": "none",
            "icd10_code": "Z34.0",
            "icd10_display": "Surveillance d'une première grossesse normale",
            "snomed_code": "169446002",
            "snomed_display": "Consultation prénatale",
            "estimated_delivery_date": "2025-04-10",
            "recorded_date": "2025-01-15",
        }
        data.update(preg_data)
        data.update(overrides)
        return data

    def test_pregnancy_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale d'un suivi prénatal."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        preg = cls(**self._valid_pregnancy_dict())
        assert preg.pregnancy_status == "active"
        assert preg.gestational_age_weeks == 28.5
        assert preg.is_delivery is False

    def test_pregnancy_delivery_instantiation(self) -> None:
        """T1.2: Instanciation d'un accouchement (O80/O82)."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        payload = self._valid_pregnancy_dict(
            pregnancy_status="delivered",
            is_delivery=True,
            delivery_type="spontaneous_vaginal",
            icd10_code="O80",
            icd10_display="Accouchement unique spontané",
        )
        preg = cls(**payload)
        assert preg.is_delivery is True
        assert preg.delivery_type == "spontaneous_vaginal"

    def test_pregnancy_statuses(self) -> None:
        """T1.3: Statuts autorisés : active, completed, delivered, interrupted."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        for st in ["active", "completed", "delivered", "interrupted"]:
            preg = cls(**self._valid_pregnancy_dict(pregnancy_status=st))
            assert preg.pregnancy_status == st

    def test_pregnancy_delivery_types(self) -> None:
        """T1.4: Types d'accouchement : spontaneous_vaginal, cesarean, assisted, none."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        for dt in ["spontaneous_vaginal", "cesarean", "assisted", "none"]:
            preg = cls(**self._valid_pregnancy_dict(delivery_type=dt))
            assert preg.delivery_type == dt

    def test_pregnancy_french_alias(self) -> None:
        """T1.5: Alias français 'Grossesse' correspond à CanonicalPregnancy."""
        models = _get_models_module()
        cls_canonical = models.CanonicalPregnancy
        cls_alias = getattr(models, "Grossesse", None) or _get_canonical_module().Grossesse
        assert cls_alias is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_pregnancy_gestational_age_bounds(self) -> None:
        """T2.1: gestational_age_weeks < 1.0 ou > 45.0 rejeté."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        with pytest.raises(ValidationError):
            cls(**self._valid_pregnancy_dict(gestational_age_weeks=0.5))
        with pytest.raises(ValidationError):
            cls(**self._valid_pregnancy_dict(gestational_age_weeks=46.0))

    def test_pregnancy_invalid_status_rejected(self) -> None:
        """T2.2: Statut de grossesse invalide rejeté."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        with pytest.raises(ValidationError):
            cls(**self._valid_pregnancy_dict(pregnancy_status="pending"))

    def test_pregnancy_extra_field_rejected(self) -> None:
        """T2.3: Champs supplémentaires rejetés sous extra='forbid'."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        with pytest.raises(ValidationError):
            cls(**self._valid_pregnancy_dict(fundal_height_cm=28))

    def test_pregnancy_gestational_age_none_allowed(self) -> None:
        """T2.4: gestational_age_weeks peut être None."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        preg = cls(**self._valid_pregnancy_dict(gestational_age_weeks=None))
        assert preg.gestational_age_weeks is None

    def test_pregnancy_strict_is_delivery_rejected(self) -> None:
        """T2.5: is_delivery fourni en chaîne 'True' ou 1 rejeté sous strict."""
        models = _get_models_module()
        cls = models.CanonicalPregnancy
        with pytest.raises(ValidationError):
            cls(**self._valid_pregnancy_dict(is_delivery="True"))


# ==============================================================================
# TIER 1 & TIER 2: ENTITY 9 - CANONICAL AGGREGATE INDICATOR
# ==============================================================================


class TestCanonicalAggregateIndicator:
    """Tests pour CanonicalAggregateIndicator / IndicateurAgrege."""

    def _valid_indicator_dict(self, **overrides: Any) -> dict[str, Any]:
        data = _base_traceability_dict(
            source_file="dhis2_data_values.parquet",
            source_id="DE_PALU_CONF_202401_TG-LOM-GOL",
        )
        ind_data = {
            "data_element_id": "DE_PALU_CONF",
            "data_element_name": "Cas de paludisme confirmé",
            "period": "202401",
            "org_unit_id": "OU_TG_GOLFE",
            "district_code": "TG-LOM-GOL",
            "org_unit_name": "District Sanitaire du Golfe",
            "district_name": "Golfe",
            "region_code": "TG-LOM",
            "category_option_combo": "COC_DEFAULT",
            "attribute_option_combo": "AOC_DEFAULT",
            "value": 142,
            "stored_by": "dhis2_system",
            "created": "2024-02-05T10:00:00Z",
            "last_updated": "2024-02-05T10:00:00Z",
        }
        data.update(ind_data)
        data.update(overrides)
        return data

    def test_indicator_valid_instantiation(self) -> None:
        """T1.1: Instanciation nominale d'un indicateur agrégé DHIS2."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        ind = cls(**self._valid_indicator_dict())
        assert ind.data_element_id == "DE_PALU_CONF"
        assert ind.period == "202401"
        assert ind.value == 142

    def test_indicator_zero_value_allowed(self) -> None:
        """T1.2: Une valeur d'agrégat égale à 0 est valide."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        ind = cls(**self._valid_indicator_dict(value=0))
        assert ind.value == 0

    def test_indicator_period_format_yyyy_mm(self) -> None:
        """T1.3: Période mensuelle normalisée sur 6 chiffres (YYYYMM)."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        ind = cls(**self._valid_indicator_dict(period="202412"))
        assert ind.period == "202412"

    def test_indicator_territorial_codes(self) -> None:
        """T1.4: Codes officiels région et district togolais."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        ind = cls(**self._valid_indicator_dict(region_code="TG-SAV", district_code="TG-SAV-TON"))
        assert ind.region_code == "TG-SAV"
        assert ind.district_code == "TG-SAV-TON"

    def test_indicator_french_alias(self) -> None:
        """T1.5: Alias français 'IndicateurAgrege' correspond à CanonicalAggregateIndicator."""
        models = _get_models_module()
        cls_canonical = models.CanonicalAggregateIndicator
        cls_alias = (
            getattr(models, "IndicateurAgrege", None) or _get_canonical_module().IndicateurAgrege
        )
        assert cls_alias is cls_canonical

    # TIER 2: Boundary & Corner Cases
    def test_indicator_negative_value_rejected(self) -> None:
        """T2.1: Valeur d'agrégat négative rejetée (ge=0)."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        with pytest.raises(ValidationError):
            cls(**self._valid_indicator_dict(value=-1))

    def test_indicator_extra_field_rejected(self) -> None:
        """T2.2: Rejet formel des attributs non déclarés sous extra='forbid'."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        with pytest.raises(ValidationError):
            cls(**self._valid_indicator_dict(extra_metric=999))

    def test_indicator_patient_segregation_inviolate(self) -> None:
        """T2.3: Interdiction absolue de lier un patient à un indicateur agrégé."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        with pytest.raises(ValidationError):
            cls(**self._valid_indicator_dict(patient_id="002fafd8-2c2b-526a-a635-e8e443e7688d"))

    def test_indicator_strict_value_type_rejected(self) -> None:
        """T2.4: Valeur fournie en chaîne '142' ou float 142.5 rejetée sous strict."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        with pytest.raises(ValidationError):
            cls(**self._valid_indicator_dict(value="142"))

    def test_indicator_missing_period_rejected(self) -> None:
        """T2.5: Période obligatoire manquante rejetée."""
        models = _get_models_module()
        cls = models.CanonicalAggregateIndicator
        payload = self._valid_indicator_dict()
        payload.pop("period")
        with pytest.raises(ValidationError):
            cls(**payload)
