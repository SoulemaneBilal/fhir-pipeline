"""Tests for the Resource Validator engine against Togo IG Profiles (Étape 11 - M4).

Verifies:
- src/ig/validator.py: ResourceValidator class, ValidationReport, DatasetValidationSummary.
- Validation of JSON dictionaries against StructureDefinitions / fhir.resources.
- File-level validation and batch dataset validation.
- Conformance testing of gold/canonical datasets (data/canonical/ & data/truth/).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from src.terminology.uris import (
    URI_PROFILE_ENCOUNTER,
    URI_PROFILE_PATIENT,
)

IS_STRICT = os.environ.get("STRICT_E2E") == "1"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _get_validator_module() -> Any:
    """Importe dynamiquement src.ig.validator."""
    try:
        import src.ig.validator as validator

        return validator
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.ig.validator manquant (M4) : {exc}")
        pytest.skip(f"src.ig.validator en attente d'implémentation (M4) : {exc}")


class TestResourceValidatorInterface:
    """Unit and interface tests for src/ig/validator.py."""

    def test_validation_report_dataclass(self) -> None:
        """Verify ValidationReport fields (is_valid, profile_url, errors, warnings)."""
        validator = _get_validator_module()
        report = validator.ValidationReport(
            is_valid=True,
            profile_url=URI_PROFILE_PATIENT,
            errors=[],
            warnings=["Informational warning"],
        )
        assert report.is_valid is True
        assert report.profile_url == URI_PROFILE_PATIENT
        assert len(report.errors) == 0
        assert len(report.warnings) == 1

    def test_validator_instantiation_with_custom_dir(self, tmp_path: Path) -> None:
        """Verify ResourceValidator can be instantiated with a custom profiles directory."""
        validator = _get_validator_module()
        v = validator.ResourceValidator(profiles_dir=tmp_path)
        assert v.profiles_dir == tmp_path

    def test_validate_valid_patient_resource(self) -> None:
        """Verify validate_resource passes on a fully compliant TogoPatient dictionary."""
        validator = _get_validator_module()
        v = validator.ResourceValidator()

        valid_patient = {
            "resourceType": "Patient",
            "id": "tg-pat-val-001",
            "meta": {"profile": [URI_PROFILE_PATIENT]},
            "identifier": [
                {
                    "system": "http://interop-sante.gouv.tg/fhir/sid/patient-mpi",
                    "value": "urn:uuid:12345678-1234-5678-1234-567812345678",
                }
            ],
            "gender": "female",
            "birthDate": "1990-05-15",
        }
        report = v.validate_resource(valid_patient, profile_url=URI_PROFILE_PATIENT)
        assert report.is_valid is True
        assert len(report.errors) == 0

    def test_validate_invalid_resource_detects_errors(self) -> None:
        """Verify validate_resource reports errors on an invalid resource dictionary."""
        validator = _get_validator_module()
        v = validator.ResourceValidator()

        # Missing mandatory elements
        invalid_encounter = {
            "resourceType": "Encounter",
            "id": "bad-enc-001",
            # Missing status and class
        }
        report = v.validate_resource(invalid_encounter, profile_url=URI_PROFILE_ENCOUNTER)
        assert report.is_valid is False
        assert len(report.errors) > 0

    def test_validate_file_on_disk(self, tmp_path: Path) -> None:
        """Verify validate_file loads JSON from disk and produces ValidationReport."""
        validator = _get_validator_module()
        v = validator.ResourceValidator()

        sample_file = tmp_path / "patient.json"
        sample_file.write_text(
            json.dumps(
                {
                    "resourceType": "Patient",
                    "id": "p-file-1",
                    "gender": "male",
                    "birthDate": "2000-01-01",
                }
            )
        )
        report = v.validate_file(sample_file)
        assert report.is_valid is True

    def test_validate_dataset_summary(self) -> None:
        """Verify validate_dataset aggregates validation statistics over a list of resources."""
        validator = _get_validator_module()
        v = validator.ResourceValidator()

        batch = [
            {
                "resourceType": "Patient",
                "id": "p1",
                "gender": "female",
                "birthDate": "1990-01-01",
            },
            {
                "resourceType": "Patient",
                "id": "p2",
                "gender": "male",
                "birthDate": "1992-02-02",
            },
            {"resourceType": "Encounter"},  # Invalid
        ]
        summary = v.validate_dataset(batch)
        assert summary.total_count == 3
        assert summary.valid_count == 2
        assert summary.invalid_count == 1


class TestTogoProfileConstraintsValidation:
    """Tests enforcing the 9 Togo IG profile constraints and invariants (INV-02, UCUM, PEV)."""

    def test_togo_patient_missing_gender_rejected(self) -> None:
        """TogoPatient requires gender (1..1)."""
        validator = _get_validator_module()
        v = validator.ResourceValidator()
        report = v.validate_resource(
            {"resourceType": "Patient", "id": "p-no-gender"},
            profile_url=URI_PROFILE_PATIENT,
        )
        assert report.is_valid is False
        assert any(err.rule_id == "TOGO-PAT-GENDER" for err in report.errors)

    def test_togo_observation_missing_ucum_system_rejected(self) -> None:
        """TogoObservation requires UCUM system on valueQuantity."""
        from src.terminology.uris import URI_LOINC, URI_PROFILE_OBSERVATION

        validator = _get_validator_module()
        v = validator.ResourceValidator()
        obs = {
            "resourceType": "Observation",
            "id": "obs-bad-ucum",
            "status": "final",
            "code": {"coding": [{"system": URI_LOINC, "code": "8310-5"}]},
            "subject": {"reference": "Patient/p1"},
            "valueQuantity": {"value": 38.5, "unit": "Cel"},
        }
        report = v.validate_resource(obs, profile_url=URI_PROFILE_OBSERVATION)
        assert report.is_valid is False
        assert any(err.rule_id == "TOGO-OBS-UCUM-SYSTEM" for err in report.errors)

    def test_togo_procedure_inv02_rejects_male_cesarean(self) -> None:
        """Invariant INV-02 rejects cesarean section on a male patient in a batch."""
        from src.terminology.uris import URI_PROFILE_PROCEDURE, URI_SNOMED_CT

        validator = _get_validator_module()
        v = validator.ResourceValidator()
        batch = [
            {"resourceType": "Patient", "id": "pat-m-1", "gender": "male"},
            {
                "resourceType": "Procedure",
                "id": "proc-cesarean-male",
                "meta": {"profile": [URI_PROFILE_PROCEDURE]},
                "status": "completed",
                "code": {"coding": [{"system": URI_SNOMED_CT, "code": "11466000"}]},
                "subject": {"reference": "Patient/pat-m-1"},
            },
        ]
        summary = v.validate_dataset(batch)
        assert summary.total_count == 2
        assert summary.valid_count == 1
        assert summary.invalid_count == 1
        assert summary.error_counts_by_rule.get("TOGO-INV-02") == 1

    def test_togo_immunization_invalid_dose_rejected(self) -> None:
        """Invariant inv-imm-dose rejects doseNumberPositiveInt outside [1..5]."""
        from src.terminology.uris import URI_CS_PEV_VACCINES, URI_PROFILE_IMMUNIZATION

        validator = _get_validator_module()
        v = validator.ResourceValidator()
        imm = {
            "resourceType": "Immunization",
            "id": "imm-bad-dose",
            "status": "completed",
            "vaccineCode": {"coding": [{"system": URI_CS_PEV_VACCINES, "code": "PENTA"}]},
            "patient": {"reference": "Patient/p1"},
            "occurrenceDateTime": "2026-10-15T09:00:00Z",
            "protocolApplied": [{"doseNumberPositiveInt": 9}],
        }
        report = v.validate_resource(imm, profile_url=URI_PROFILE_IMMUNIZATION)
        assert report.is_valid is False
        assert any(err.rule_id == "TOGO-INV-IMM-DOSE" for err in report.errors)

    def test_togo_encounter_chronological_inversion_rejected(self) -> None:
        """TogoEncounter rejects period.start > period.end."""
        validator = _get_validator_module()
        v = validator.ResourceValidator()
        enc = {
            "resourceType": "Encounter",
            "id": "enc-bad-chrono",
            "status": "finished",
            "class": {
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
            },
            "subject": {"reference": "Patient/p1"},
            "period": {
                "start": "2026-10-15T12:00:00Z",
                "end": "2026-10-15T09:00:00Z",
            },
        }
        report = v.validate_resource(enc, profile_url=URI_PROFILE_ENCOUNTER)
        assert report.is_valid is False
        assert any(err.rule_id == "TOGO-ENC-CHRONO" for err in report.errors)

    def test_togo_location_invalid_gps_rejected(self) -> None:
        """TogoLocation rejects latitude outside [-90, 90]."""
        from src.terminology.uris import URI_PROFILE_LOCATION

        validator = _get_validator_module()
        v = validator.ResourceValidator()
        loc = {
            "resourceType": "Location",
            "id": "loc-bad-gps",
            "name": "FOSA Test",
            "position": {"latitude": 125.0, "longitude": 1.2},
        }
        report = v.validate_resource(loc, profile_url=URI_PROFILE_LOCATION)
        assert report.is_valid is False
        assert any(err.rule_id == "TOGO-LOC-GPS-LAT" for err in report.errors)

    def test_validate_all_9_compiled_structure_definitions(self) -> None:
        """All 9 compiled Togo StructureDefinitions in ig/fsh-generated/resources/ must be conformant."""
        validator = _get_validator_module()
        v = validator.ResourceValidator(
            profiles_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources"
        )
        summary = v.validate_profiles_artifacts("all")
        assert summary.total_count == 9
        assert summary.valid_count == 9
        assert summary.invalid_count == 0

    def test_validate_gold_canonical_and_truth_datasets(self) -> None:
        """Gold/canonical datasets must validate at 100% conformance against Togo IG profiles."""
        validator = _get_validator_module()
        v = validator.ResourceValidator(
            profiles_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources"
        )

        canonical_dir = PROJECT_ROOT / "data" / "canonical"
        if canonical_dir.exists():
            canonical_results = v.validate_gold_parquet_dataset(
                dataset_dir=canonical_dir,
                dataset_type="canonical",
                profile_filter="all",
                sample_limit=25,
            )
            assert len(canonical_results) == 9
            for prof_name, summary in canonical_results.items():
                assert summary.total_count > 0, f"Aucune ressource projetée pour {prof_name}"
                assert summary.invalid_count == 0, (
                    f"{prof_name} a {summary.invalid_count} erreur(s) : {summary.error_counts_by_rule}"
                )

        truth_dir = PROJECT_ROOT / "data" / "truth"
        if truth_dir.exists():
            truth_results = v.validate_gold_parquet_dataset(
                dataset_dir=truth_dir,
                dataset_type="truth",
                profile_filter="all",
                sample_limit=25,
            )
            assert len(truth_results) >= 7
            for prof_name, summary in truth_results.items():
                assert summary.total_count > 0
                assert summary.invalid_count == 0, (
                    f"{prof_name} (truth) a {summary.invalid_count} erreur(s) : {summary.error_counts_by_rule}"
                )
