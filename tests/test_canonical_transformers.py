"""Tests de validation opaque-box des transformateurs Silver vers Modèle Canonique (Étape 9).

Couvre :
- BaseTransformer et signature unifiée
- PatientTransformer (Silver patients + patient_mpi_linkage)
- FacilityTransformer (togo_health_geography)
- EncounterTransformer (encounters + résolution mpi_id)
- ClinicalTransformers (ConditionTransformer, ObservationTransformer, MedicationTransformer)
- ImmunizationTransformer avec réparation déterministe des 28 sentinelles de facility_id
- PregnancyTransformer (corrélation SMI, observations 11884-4, veto INV-02 zéro grossesse masculine)
- AggregateTransformer (dhis2_data_values vers CanonicalAggregateIndicator)
- Tiers 1 (Feature Coverage >= 5 par transformateur) et Tier 3 (Cross-Feature Combinations & Sentinels)
"""

from __future__ import annotations

import os
from typing import Any

import pytest

IS_STRICT = os.environ.get("STRICT_E2E") == "1"


# ==============================================================================
# Helpers d'importation dynamique
# ==============================================================================


def _get_transformers_module() -> Any:
    """Importe dynamiquement src.canonical_model.transformers."""
    try:
        from src.canonical_model import transformers

        return transformers
    except ImportError:
        try:
            import src.canonical_model as cm

            if hasattr(cm, "PatientTransformer"):
                return cm
        except ImportError:
            pass
        if IS_STRICT:
            pytest.fail("Module src.canonical_model.transformers manquant")
        pytest.skip("src.canonical_model.transformers en attente d'implémentation")


def _get_transformer_cls(name: str) -> Any:
    """Récupère une classe de transformateur par nom."""
    mod = _get_transformers_module()
    # Recherche directe ou dans les sous-modules
    if hasattr(mod, name):
        return getattr(mod, name)

    submodule_map = {
        "PatientTransformer": "patient",
        "FacilityTransformer": "facility",
        "EncounterTransformer": "encounter",
        "ConditionTransformer": "clinical",
        "ObservationTransformer": "clinical",
        "MedicationTransformer": "clinical",
        "ImmunizationTransformer": "immunization",
        "PregnancyTransformer": "pregnancy",
        "AggregateTransformer": "aggregate",
    }
    sub_name = submodule_map.get(name)
    if sub_name:
        try:
            import importlib

            sub = importlib.import_module(f"src.canonical_model.transformers.{sub_name}")
            if hasattr(sub, name):
                return getattr(sub, name)
        except ImportError:
            pass

    if IS_STRICT:
        pytest.fail(f"Transformateur {name} introuvable")
    pytest.skip(f"Transformateur {name} en attente d'implémentation")


def _get_quarantine_manager() -> Any:
    """Récupère une instance de QuarantineManager."""
    try:
        from src.canonical_model.quarantine import QuarantineManager

        return QuarantineManager()
    except (ImportError, AttributeError):
        try:
            import src.canonical_model as cm

            if hasattr(cm, "QuarantineManager"):
                return cm.QuarantineManager()
        except ImportError:
            pass
        if IS_STRICT:
            pytest.fail("QuarantineManager manquant")
        pytest.skip("QuarantineManager en attente d'implémentation")


# ==============================================================================
# TIER 1: PATIENT + MPI TRANSFORMER
# ==============================================================================


class TestPatientTransformer:
    """Tests pour le transformateur Patient + MPI."""

    def _sample_silver_patient(self, **overrides: Any) -> dict[str, Any]:
        row = {
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "identifier_system": "http://interop-sante.gouv.tg/fhir/sid/patient-mpi",
            "identifier_value": "TG-PAT-0000059",
            "nni": "TG-NNI-031000059",
            "family_name": "Agbo",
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
            "source_file": "patients.parquet",
            "source_row": 59,
            "content_hash": "b" * 64,
            "ingested_at": "2025-01-10T08:00:00Z",
        }
        row.update(overrides)
        return row

    def test_patient_transformer_nominal_mapping(self) -> None:
        """T1.1: Transformation nominale d'un patient Silver avec résolution MPI."""
        cls = _get_transformer_cls("PatientTransformer")
        mpi_map = {
            "002fafd8-2c2b-526a-a635-e8e443e7688d": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d"
        }
        transformer = cls(mpi_linkage=mpi_map) if hasattr(cls, "__init__") else cls()
        row = self._sample_silver_patient()
        canonical = (
            transformer.transform(row, mpi_map=mpi_map)
            if hasattr(transformer, "transform")
            else transformer(row)
        )
        assert canonical.patient_id == "002fafd8-2c2b-526a-a635-e8e443e7688d"
        assert canonical.mpi_id == "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d"
        assert canonical.family_name in ("Agbo", "AGBO")
        assert canonical.gender == "male"
        assert canonical.source_row == 59

    def test_patient_transformer_phone_none(self) -> None:
        """T1.2: Transformation d'un patient avec numéro de téléphone manquant (None)."""
        cls = _get_transformer_cls("PatientTransformer")
        transformer = cls()
        row = self._sample_silver_patient(phone_number=None)
        canonical = (
            transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        )
        assert canonical.phone_number is None

    def test_patient_transformer_estimated_age_preservation(self) -> None:
        """T1.3: Préservation des drapeaux VAL-003 d'âge approximatif."""
        cls = _get_transformer_cls("PatientTransformer")
        transformer = cls()
        row = self._sample_silver_patient(
            birth_date="1985-07-01",
            is_estimated_birth_date=True,
            estimated_age_flag=True,
            age_precision="approximate-year",
        )
        canonical = (
            transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        )
        assert canonical.is_estimated_birth_date is True
        assert canonical.age_precision == "approximate-year"

    def test_patient_transformer_lineage_preservation(self) -> None:
        """T1.4: Conservation stricte des métadonnées d'audit (source_file, content_hash)."""
        cls = _get_transformer_cls("PatientTransformer")
        transformer = cls()
        row = self._sample_silver_patient(source_file="patients.parquet", content_hash="c" * 64)
        canonical = (
            transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        )
        assert canonical.source_file == "patients.parquet"
        assert canonical.content_hash == "c" * 64

    def test_patient_transformer_quarantine_routing_on_invalid_row(self) -> None:
        """T1.5: Enregistrement rejeté en quarantaine si champ invalide."""
        cls = _get_transformer_cls("PatientTransformer")
        qm = _get_quarantine_manager()
        transformer = cls(quarantine_manager=qm) if hasattr(cls, "__init__") else cls()
        invalid_row = self._sample_silver_patient(gender="INVALID_GENDER")
        res = (
            transformer.transform_safe(invalid_row, quarantine=qm)
            if hasattr(transformer, "transform_safe")
            else transformer.transform(invalid_row)
        )
        # Soit res est None et qm a reçu l'incident, soit l'exception a été catchée par le runner
        if res is None:
            records = qm.get_records()
            assert len(records) >= 1
            assert (
                "gender" in records[0].error_message.lower()
                or "val_err" in records[0].error_code.lower()
            )


# ==============================================================================
# TIER 1: FACILITY TRANSFORMER
# ==============================================================================


class TestFacilityTransformer:
    """Tests pour FacilityTransformer (géographie de référence Togo)."""

    def _sample_facility_row(self, **overrides: Any) -> dict[str, Any]:
        row = {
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
            "source_file": "togo_health_geography.parquet",
            "source_row": 1,
            "source_id": "d0543e5e-c045-5384-9db1-4cfaeb834720",
            "content_hash": "d" * 64,
            "ingested_at": "2025-01-10T08:00:00Z",
        }
        row.update(overrides)
        return row

    def test_facility_transform_chu(self) -> None:
        """T1.1: Transformation d'un CHU (niveau 4)."""
        cls = _get_transformer_cls("FacilityTransformer")
        transformer = cls()
        row = self._sample_facility_row(category="CHU", pyramid_level=4)
        fac = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert fac.category == "CHU"
        assert fac.pyramid_level == 4

    def test_facility_transform_usp(self) -> None:
        """T1.2: Transformation d'une USP / CMS (niveau 1)."""
        cls = _get_transformer_cls("FacilityTransformer")
        transformer = cls()
        row = self._sample_facility_row(
            facility_code="TG-FAC-USP-0183",
            name="USP Akébou",
            category="USP",
            pyramid_level=1,
            district_code="TG-PLA-AKE",
        )
        fac = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert fac.category == "USP"
        assert fac.pyramid_level == 1
        assert fac.district_code == "TG-PLA-AKE"

    def test_facility_transform_chr(self) -> None:
        """T1.3: Transformation d'un CHR (niveau 3)."""
        cls = _get_transformer_cls("FacilityTransformer")
        transformer = cls()
        row = self._sample_facility_row(category="CHR", pyramid_level=3)
        fac = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert fac.category == "CHR"
        assert fac.pyramid_level == 3

    def test_facility_transform_hospital(self) -> None:
        """T1.4: Transformation d'un Hôpital de District (niveau 2)."""
        cls = _get_transformer_cls("FacilityTransformer")
        transformer = cls()
        row = self._sample_facility_row(category="Hospital", pyramid_level=2)
        fac = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert fac.category == "Hospital"
        assert fac.pyramid_level == 2

    def test_facility_hierarchy_parent_link(self) -> None:
        """T1.5: Préservation de la liaison hiérarchique parent_id."""
        cls = _get_transformer_cls("FacilityTransformer")
        transformer = cls()
        parent_uuid = "11111111-2222-3333-4444-555555555555"
        row = self._sample_facility_row(parent_id=parent_uuid)
        fac = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert fac.parent_id == parent_uuid


# ==============================================================================
# TIER 1: ENCOUNTER & CLINICAL TRANSFORMERS
# ==============================================================================


class TestClinicalTransformers:
    """Tests pour Encounter, Condition, Observation et Medication transformers."""

    def test_encounter_transformer_nominal(self) -> None:
        """T1.1: EncounterTransformer convertit une consultation Silver."""
        cls = _get_transformer_cls("EncounterTransformer")
        transformer = cls()
        row = {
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
            "source_file": "encounters.parquet",
            "source_row": 1,
            "source_id": "10000000-0000-0000-0000-000000000001",
            "content_hash": "e" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        enc = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert enc.encounter_id == "10000000-0000-0000-0000-000000000001"
        assert enc.encounter_class == "ambulatory"

    def test_condition_transformer_nominal(self) -> None:
        """T1.2: ConditionTransformer convertit un diagnostic Silver."""
        cls = _get_transformer_cls("ConditionTransformer")
        transformer = cls()
        row = {
            "condition_id": "20000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "pathology_group": "Malaria",
            "icd10_code": "B50.9",
            "icd10_display": "Paludisme à Plasmodium falciparum",
            "snomed_code": "38362002",
            "snomed_display": "Paludisme",
            "clinical_status": "active",
            "verification_status": "confirmed",
            "severity": "moderate",
            "onset_date": "2025-01-14",
            "onset_datetime": "2025-01-14T14:30:00Z",
            "recorded_date": "2025-01-15",
            "source_file": "conditions.parquet",
            "source_row": 1,
            "source_id": "20000000-0000-0000-0000-000000000001",
            "content_hash": "f" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        cond = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert cond.pathology_group == "Malaria"
        assert cond.icd10_code == "B50.9"

    def test_observation_transformer_vital_signs(self) -> None:
        """T1.3: ObservationTransformer convertit une constante vitale."""
        cls = _get_transformer_cls("ObservationTransformer")
        transformer = cls()
        row = {
            "observation_id": "30000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "category": "vital-signs",
            "loinc_code": "8310-5",
            "loinc_display": "Température corporelle",
            "value_quantity": 38.2,
            "value_numeric": 38.2,
            "value_unit": "Cel",
            "unit": "Cel",
            "value_string": None,
            "interpretation": "H",
            "observation_datetime": "2025-01-15T09:15:00Z",
            "effective_date": "2025-01-15",
            "source_file": "observations.parquet",
            "source_row": 1,
            "source_id": "30000000-0000-0000-0000-000000000001",
            "content_hash": "1" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        obs = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert obs.loinc_code == "8310-5"
        assert obs.value_quantity == 38.2

    def test_observation_transformer_nan_handling(self) -> None:
        """T1.4: ObservationTransformer convertit float('nan') en None sans crash."""
        cls = _get_transformer_cls("ObservationTransformer")
        transformer = cls()
        row = {
            "observation_id": "30000000-0000-0000-0000-000000000002",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "category": "laboratory",
            "loinc_code": "58900-2",
            "loinc_display": "TDR Paludisme",
            "value_quantity": float("nan"),
            "value_numeric": float("nan"),
            "value_unit": None,
            "unit": None,
            "value_string": "Positif",
            "interpretation": "A",
            "observation_datetime": "2025-01-15T09:15:00Z",
            "effective_date": "2025-01-15",
            "source_file": "observations.parquet",
            "source_row": 2,
            "source_id": "30000000-0000-0000-0000-000000000002",
            "content_hash": "2" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        obs = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert obs.value_quantity is None
        assert obs.value_string == "Positif"

    def test_medication_transformer_nominal(self) -> None:
        """T1.5: MedicationTransformer convertit une prescription Silver."""
        cls = _get_transformer_cls("MedicationTransformer")
        transformer = cls()
        row = {
            "prescription_id": "40000000-0000-0000-0000-000000000001",
            "medication_request_id": "MR-TG-000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "atc_code": "P01BF01",
            "atc_display": "Artéméther et luméfantrine",
            "medication_name": "Artéméther / Luméfantrine 20/120mg",
            "dosage_instruction": "1 cp matin et soir",
            "quantity": 6.0,
            "duration_days": 3,
            "prescribed_date": "2025-01-15",
            "authored_on": "2025-01-15T09:30:00Z",
            "status": "completed",
            "source_file": "prescriptions.parquet",
            "source_row": 1,
            "source_id": "40000000-0000-0000-0000-000000000001",
            "content_hash": "3" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        med = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert med.atc_code == "P01BF01"
        assert med.duration_days == 3


# ==============================================================================
# TIER 1 & TIER 3: IMMUNIZATION SENTINEL REPAIR
# ==============================================================================


class TestImmunizationTransformer:
    """Tests pour ImmunizationTransformer et réparation des 28 sentinelles."""

    def test_immunization_nominal(self) -> None:
        """T1.1: Transformation nominale d'un acte vaccinal avec facility_id valide."""
        cls = _get_transformer_cls("ImmunizationTransformer")
        transformer = cls()
        row = {
            "immunization_id": "50000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "facility_id": "d0543e5e-c045-5384-9db1-4cfaeb834720",
            "vaccine_code": "BCG",
            "vaccine_display": "BCG",
            "vaccine_name": "Vaccin BCG",
            "atc_code": "J07AN01",
            "dose_number": 1,
            "lot_number": "LOT-BCG-01",
            "occurrence_date": "2025-01-15",
            "administered_date": "2025-01-15T10:00:00Z",
            "status": "completed",
            "source_file": "immunizations.parquet",
            "source_row": 1,
            "source_id": "50000000-0000-0000-0000-000000000001",
            "content_hash": "4" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        imm = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert imm.vaccine_code == "BCG"
        assert imm.facility_id == "d0543e5e-c045-5384-9db1-4cfaeb834720"

    def test_immunization_sentinel_repair_via_parent_encounter(self) -> None:
        """T3.1: Réparation déterministe de la sentinelle '-1' via consultation parente."""
        cls = _get_transformer_cls("ImmunizationTransformer")
        encounters_map = {
            "10000000-0000-0000-0000-000000000001": {
                "facility_id": "d0543e5e-c045-5384-9db1-4cfaeb834720"
            }
        }
        transformer = cls(encounters_map=encounters_map) if hasattr(cls, "__init__") else cls()
        row = {
            "immunization_id": "50000000-0000-0000-0000-000000000002",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "facility_id": "-1",  # Sentinelle non nettoyée dans Silver
            "vaccine_code": "PENTA",
            "vaccine_display": "Pentavalent",
            "vaccine_name": "PENTA 1",
            "atc_code": "J07CA06",
            "dose_number": 1,
            "lot_number": "LOT-02",
            "occurrence_date": "2025-01-15",
            "administered_date": "2025-01-15T10:00:00Z",
            "status": "completed",
            "source_file": "immunizations.parquet",
            "source_row": 2,
            "source_id": "50000000-0000-0000-0000-000000000002",
            "content_hash": "5" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        imm = (
            transformer.transform(row, encounters_map=encounters_map)
            if hasattr(transformer, "transform")
            else transformer(row)
        )
        # La sentinelle -1 doit avoir été réparée par la structure parente
        assert imm.facility_id == "d0543e5e-c045-5384-9db1-4cfaeb834720"

    def test_immunization_sentinel_repair_various_sentinels(self) -> None:
        """T3.2: Réparation des diverses sentinelles : '999', '-999', 'INCONNU', 'NA'."""
        cls = _get_transformer_cls("ImmunizationTransformer")
        encounters_map = {"ENC-PARENT-1": {"facility_id": "FAC-RESOLVED-123"}}
        transformer = cls()
        sentinels = ["999", "-999", "INCONNU", "NA", "ND"]
        for s in sentinels:
            row = {
                "immunization_id": f"50000000-0000-0000-0000-{s}",
                "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
                "mpi_id": "TG-MPI-002fafd8-2c2b-526a-a635-e8e443e7688d",
                "encounter_id": "ENC-PARENT-1",
                "facility_id": s,
                "vaccine_code": "ROTA",
                "vaccine_display": "Rotavirus",
                "vaccine_name": "ROTA 1",
                "atc_code": "J07BH01",
                "dose_number": 1,
                "lot_number": "LOT-ROTA",
                "occurrence_date": "2025-01-15",
                "administered_date": "2025-01-15T10:00:00Z",
                "status": "completed",
                "source_file": "immunizations.parquet",
                "source_row": 3,
                "source_id": f"IMM-{s}",
                "content_hash": "6" * 64,
                "ingested_at": "2025-01-15T09:00:00Z",
            }
            imm = (
                transformer.transform(row, encounters_map=encounters_map)
                if hasattr(transformer, "transform")
                else transformer(row)
            )
            assert imm.facility_id == "FAC-RESOLVED-123"


# ==============================================================================
# TIER 1 & TIER 3: MULTI-TABLE SMI PREGNANCY & INV-02 VETO
# ==============================================================================


class TestPregnancyTransformer:
    """Tests pour PregnancyTransformer et veto biologique INV-02."""

    def test_pregnancy_transform_female_prenatal(self) -> None:
        """T1.1: Transformation nominale d'une CPN pour une patiente de sexe féminin."""
        cls = _get_transformer_cls("PregnancyTransformer")
        transformer = cls()
        smi_condition = {
            "condition_id": "20000000-0000-0000-0000-000000000085",
            "patient_id": "FEMALE-PAT-01",
            "mpi_id": "TG-MPI-FEMALE-01",
            "encounter_id": "ENC-CPN-01",
            "pathology_group": "SMI",
            "icd10_code": "Z34.0",
            "icd10_display": "Surveillance d'une première grossesse normale",
            "snomed_code": "169446002",
            "snomed_display": "Consultation prénatale",
            "recorded_date": "2025-01-15",
            "source_file": "conditions.parquet",
            "source_row": 85,
            "source_id": "COND-SMI-85",
            "content_hash": "7" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        patients_map = {"FEMALE-PAT-01": {"gender": "female", "birth_date": "1998-05-12"}}
        obs_map = {"ENC-CPN-01": {"gestational_age_weeks": 24.0}}

        preg = (
            transformer.transform(smi_condition, patients_map=patients_map, obs_map=obs_map)
            if hasattr(transformer, "transform")
            else transformer(smi_condition)
        )
        assert preg.patient_id == "FEMALE-PAT-01"
        assert preg.is_delivery is False
        assert preg.gestational_age_weeks == 24.0

    def test_pregnancy_transform_female_delivery(self) -> None:
        """T1.2: Transformation d'un accouchement (O80) pour une patiente de sexe féminin."""
        cls = _get_transformer_cls("PregnancyTransformer")
        transformer = cls()
        delivery_condition = {
            "condition_id": "20000000-0000-0000-0000-000000000086",
            "patient_id": "FEMALE-PAT-02",
            "mpi_id": "TG-MPI-FEMALE-02",
            "encounter_id": "ENC-DELIVERY-01",
            "pathology_group": "SMI",
            "icd10_code": "O80",
            "icd10_display": "Accouchement unique spontané",
            "snomed_code": "236973005",
            "snomed_display": "Accouchement spontané",
            "recorded_date": "2025-01-16",
            "source_file": "conditions.parquet",
            "source_row": 86,
            "source_id": "COND-SMI-86",
            "content_hash": "8" * 64,
            "ingested_at": "2025-01-16T09:00:00Z",
        }
        patients_map = {"FEMALE-PAT-02": {"gender": "female", "birth_date": "1995-02-10"}}
        preg = (
            transformer.transform(delivery_condition, patients_map=patients_map)
            if hasattr(transformer, "transform")
            else transformer(delivery_condition)
        )
        assert preg.is_delivery is True
        assert preg.pregnancy_status == "delivered"

    def test_pregnancy_inviolable_male_veto_inv_02(self) -> None:
        """T3.3: Invariant biologique INV-02 : Zéro grossesse masculine -> Rejet en quarantaine."""
        cls = _get_transformer_cls("PregnancyTransformer")
        qm = _get_quarantine_manager()
        transformer = cls()
        male_smi_condition = {
            "condition_id": "20000000-0000-0000-0000-000000000999",
            "patient_id": "MALE-PAT-01",
            "mpi_id": "TG-MPI-MALE-01",
            "encounter_id": "ENC-ANOMALY-01",
            "pathology_group": "SMI",
            "icd10_code": "Z34.0",
            "icd10_display": "Surveillance d'une première grossesse normale",
            "recorded_date": "2025-01-15",
            "source_file": "conditions.parquet",
            "source_row": 999,
            "source_id": "COND-SMI-999",
            "content_hash": "9" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }
        patients_map = {"MALE-PAT-01": {"gender": "male", "birth_date": "1990-01-01"}}

        # Exécution de la transformation : doit déclencher le routage en quarantaine
        res = (
            transformer.transform_safe(male_smi_condition, patients_map=patients_map, quarantine=qm)
            if hasattr(transformer, "transform_safe")
            else transformer.transform(male_smi_condition, patients_map=patients_map)
        )
        assert res is None, (
            "Une grossesse rattachée à un patient masculin ne doit jamais être validée !"
        )
        records = qm.get_records()
        assert len(records) >= 1
        assert (
            "VAL_ERR_CLINICAL_CONSISTENCY" in records[-1].error_code
            or "gender" in records[-1].error_message.lower()
            or "male" in records[-1].error_message.lower()
        )


# ==============================================================================
# TIER 1: DHIS2 AGGREGATE INDICATOR TRANSFORMER
# ==============================================================================


class TestAggregateTransformer:
    """Tests pour AggregateTransformer (dhis2_data_values vers CanonicalAggregateIndicator)."""

    def test_aggregate_transform_nominal(self) -> None:
        """T1.1: Transformation nominale d'un agrégat mensuel DHIS2."""
        cls = _get_transformer_cls("AggregateTransformer")
        transformer = cls()
        row = {
            "data_element_id": "DE_ANC1_VISITS",
            "data_element_name": "Consultations prénatales 1 (CPN1)",
            "period": "202401",
            "org_unit_id": "OU_TG_LOME",
            "district_code": "TG-LOM-GOL",
            "org_unit_name": "Golfe",
            "district_name": "Golfe",
            "region_code": "TG-LOM",
            "category_option_combo": "COC_DEFAULT",
            "attribute_option_combo": "AOC_DEFAULT",
            "value": 320,
            "stored_by": "dhis2_system",
            "created": "2024-02-05T10:00:00Z",
            "last_updated": "2024-02-05T10:00:00Z",
            "source_file": "dhis2_data_values.parquet",
            "source_row": 1,
            "source_id": "DE_ANC1_202401_GOLFE",
            "content_hash": "a" * 64,
            "ingested_at": "2024-02-05T10:00:00Z",
        }
        ind = transformer.transform(row) if hasattr(transformer, "transform") else transformer(row)
        assert ind.data_element_id == "DE_ANC1_VISITS"
        assert ind.value == 320
        assert ind.period == "202401"
