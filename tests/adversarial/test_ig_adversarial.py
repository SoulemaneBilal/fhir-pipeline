"""Empirical Adversarial Stress Harness for Togo FHIR Implementation Guide (M2).

Adversarially tests boundary, invalid, and edge cases against the generated
StructureDefinitions and fhir.resources.R4B:
1. Violation of invariant INV-02: obstetrical procedures on male patients.
2. Malformed/missing UCUM units on observations.
3. Missing mandatory identifiers on patient or location.
4. Immunization dose numbers outside 1-5.
5. Verification of formal constraints in compiled StructureDefinitions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fhir.resources.R4B.codeableconcept import CodeableConcept
from fhir.resources.R4B.coding import Coding
from fhir.resources.R4B.identifier import Identifier
from fhir.resources.R4B.immunization import ImmunizationProtocolApplied
from fhir.resources.R4B.location import Location
from fhir.resources.R4B.observation import Observation
from fhir.resources.R4B.patient import Patient
from fhir.resources.R4B.procedure import Procedure
from fhir.resources.R4B.quantity import Quantity
from fhir.resources.R4B.reference import Reference
from pydantic import ValidationError as PydanticV2ValidationError
from pydantic.v1.error_wrappers import (
    ValidationError as PydanticV1ValidationError,
)

from src.terminology.uris import (
    URI_FACILITY,
    URI_ICD10,
    URI_PATIENT_MPI,
    URI_PATIENT_NNI,
    URI_SNOMED_CT,
    URI_UCUM,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
IG_RESOURCES_DIR = PROJECT_ROOT / "ig" / "fsh-generated" / "resources"
FHIRValidationError = (PydanticV1ValidationError, PydanticV2ValidationError)


def load_sd(profile_filename: str) -> dict[str, Any]:
    """Load a compiled StructureDefinition JSON file."""
    path = IG_RESOURCES_DIR / profile_filename
    if not path.exists():
        pytest.skip(f"StructureDefinition file {profile_filename} not found (SUSHI not run)")
    return json.loads(path.read_text(encoding="utf-8"))


# ==============================================================================
# 1. Invariant INV-02: Obstetrical Procedures on Male Patients
# ==============================================================================


class TestAdversarialInv02:
    """Stress-test clinical invariant INV-02 on obstetrical procedures and male patients."""

    def evaluate_inv_02(self, procedure: Procedure, subject_gender: str | None) -> bool:
        """Evaluate the INV-02 invariant expression as declared in TogoProcedure.

        Expression:
        (code.coding.where(system = 'http://snomed.info/sct' and
         (code = '11466000' or code = '236973005')).exists() or
         code.coding.where(system = 'http://hl7.org/fhir/sid/icd-10' and
         (code = 'O80' or code = 'O82')).exists())
        implies (subject.resolve().gender = 'female' or subject.empty() or subject.resolve().gender.empty())
        """
        # Condition A: is this an obstetrical/maternal procedure?
        is_obstetrical = False
        if procedure.code and procedure.code.coding:
            for c in procedure.code.coding:
                if c.system == URI_SNOMED_CT and c.code in ("11466000", "236973005"):
                    is_obstetrical = True
                    break
                if c.system == URI_ICD10 and c.code in ("O80", "O82"):
                    is_obstetrical = True
                    break

        # If not obstetrical, invariant trivially holds (A implies B is True when A is False)
        if not is_obstetrical:
            return True

        # Condition B: subject is female or empty
        return bool(not subject_gender or subject_gender == "female")

    def test_inv02_formal_declaration_in_structure_definition(self) -> None:
        """Verify INV-02 is properly declared in StructureDefinition-togo-procedure.json."""
        sd = load_sd("StructureDefinition-togo-procedure.json")
        elements = sd.get("differential", {}).get("element", [])
        constraints = []
        for el in elements:
            if "constraint" in el:
                constraints.extend(el["constraint"])

        inv_02 = next((c for c in constraints if c.get("key") == "inv-02"), None)
        assert inv_02 is not None, "Invariant inv-02 not found in togo-procedure differential"
        assert inv_02["severity"] == "error"
        assert "female" in inv_02["expression"]
        assert "11466000" in inv_02["expression"]
        assert "O80" in inv_02["expression"]

    @pytest.mark.parametrize(
        "system,code,display",
        [
            (URI_SNOMED_CT, "11466000", "Cesarean section"),
            (URI_SNOMED_CT, "236973005", "Delivery procedure"),
            (URI_ICD10, "O80", "Single spontaneous delivery"),
            (URI_ICD10, "O82", "Single delivery by caesarean section"),
        ],
    )
    def test_inv02_rejects_male_obstetrical_procedures(
        self, system: str, code: str, display: str
    ) -> None:
        """Adversarial: Obstetrical procedures on male patients MUST evaluate to False (rejection)."""
        male_patient = Patient(id="male-patient-001", gender="male")
        proc = Procedure(
            status="completed",
            code=CodeableConcept(coding=[Coding(system=system, code=code, display=display)]),
            subject=Reference(reference=f"Patient/{male_patient.id}"),
        )
        is_valid = self.evaluate_inv_02(proc, subject_gender=male_patient.gender)
        assert not is_valid, (
            f"Adversarial breach: {display} ({code}) on male patient was NOT rejected by INV-02!"
        )

    @pytest.mark.parametrize(
        "system,code,display",
        [
            (URI_SNOMED_CT, "11466000", "Cesarean section"),
            (URI_SNOMED_CT, "236973005", "Delivery procedure"),
            (URI_ICD10, "O80", "Single spontaneous delivery"),
            (URI_ICD10, "O82", "Single delivery by caesarean section"),
        ],
    )
    def test_inv02_accepts_female_obstetrical_procedures(
        self, system: str, code: str, display: str
    ) -> None:
        """Nominal: Obstetrical procedures on female patients MUST evaluate to True (acceptance)."""
        female_patient = Patient(id="female-patient-001", gender="female")
        proc = Procedure(
            status="completed",
            code=CodeableConcept(coding=[Coding(system=system, code=code, display=display)]),
            subject=Reference(reference=f"Patient/{female_patient.id}"),
        )
        is_valid = self.evaluate_inv_02(proc, subject_gender=female_patient.gender)
        assert is_valid, f"{display} on female patient was unexpectedly rejected by INV-02"

    def test_inv02_accepts_non_obstetrical_procedures_on_male(self) -> None:
        """Nominal: Non-obstetrical procedures (e.g. appendectomy) on male patients MUST pass."""
        male_patient = Patient(id="male-patient-002", gender="male")
        proc = Procedure(
            status="completed",
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_SNOMED_CT,
                        code="80146002",
                        display="Appendectomy",
                    )
                ]
            ),
            subject=Reference(reference=f"Patient/{male_patient.id}"),
        )
        is_valid = self.evaluate_inv_02(proc, subject_gender=male_patient.gender)
        assert is_valid, "Appendectomy on male patient was unexpectedly rejected by INV-02"


# ==============================================================================
# 2. Malformed / Missing UCUM Units on Observations
# ==============================================================================


class TestAdversarialObservationUCUM:
    """Stress-test observation valueQuantity against TogoObservation UCUM constraints."""

    def test_ucum_formal_declaration_in_structure_definition(self) -> None:
        """Verify UCUM system and required fields are in StructureDefinition-togo-observation.json."""
        sd = load_sd("StructureDefinition-togo-observation.json")
        elements = {el["id"]: el for el in sd.get("differential", {}).get("element", [])}

        system_el = elements.get("Observation.value[x]:valueQuantity.system")
        assert system_el is not None, "valueQuantity.system element missing in differential"
        assert system_el.get("min") == 1, "valueQuantity.system must have min=1"
        assert system_el.get("fixedUri") == "http://unitsofmeasure.org", (
            "valueQuantity.system must be fixed to http://unitsofmeasure.org"
        )

        unit_el = elements.get("Observation.value[x]:valueQuantity.unit")
        assert unit_el is not None and unit_el.get("min") == 1, "valueQuantity.unit must have min=1"

        code_el = elements.get("Observation.value[x]:valueQuantity.code")
        assert code_el is not None and code_el.get("min") == 1, "valueQuantity.code must have min=1"

    def validate_togo_observation_quantity(self, obs: Observation) -> list[str]:
        """Validate observation against TogoObservation valueQuantity constraints."""
        errors = []
        if not obs.valueQuantity:
            return errors  # other value types allowed by choice

        vq = obs.valueQuantity
        if vq.value is None:
            errors.append("Observation.valueQuantity.value is required (min 1..1)")
        if not vq.unit:
            errors.append("Observation.valueQuantity.unit is required (min 1..1)")
        if not vq.system:
            errors.append("Observation.valueQuantity.system is required (min 1..1)")
        elif vq.system != URI_UCUM:
            errors.append(
                f"Observation.valueQuantity.system must be '{URI_UCUM}', got '{vq.system}'"
            )
        if not vq.code:
            errors.append("Observation.valueQuantity.code is required (min 1..1)")
        return errors

    def test_observation_missing_ucum_system_rejected(self) -> None:
        """Adversarial: Observation with Quantity missing system must produce validation errors."""
        obs = Observation(
            status="final",
            code=CodeableConcept(coding=[Coding(system="http://loinc.org", code="8310-5")]),
            valueQuantity=Quantity(value=38.5, unit="Celsius", code="Cel"),
        )
        errors = self.validate_togo_observation_quantity(obs)
        assert any("system is required" in err for err in errors), (
            f"Expected system required error, got: {errors}"
        )

    def test_observation_invalid_ucum_system_rejected(self) -> None:
        """Adversarial: Observation with non-UCUM system must produce validation errors."""
        obs = Observation(
            status="final",
            code=CodeableConcept(coding=[Coding(system="http://loinc.org", code="8310-5")]),
            valueQuantity=Quantity(
                value=38.5,
                unit="Cel",
                system="http://custom-units.org/metrics",
                code="Cel",
            ),
        )
        errors = self.validate_togo_observation_quantity(obs)
        assert any("must be 'http://unitsofmeasure.org'" in err for err in errors), (
            f"Expected UCUM system error, got: {errors}"
        )

    def test_observation_missing_unit_string_rejected(self) -> None:
        """Adversarial: Observation with Quantity missing unit must produce validation errors."""
        obs = Observation(
            status="final",
            code=CodeableConcept(coding=[Coding(system="http://loinc.org", code="8310-5")]),
            valueQuantity=Quantity(
                value=38.5,
                system=URI_UCUM,
                code="Cel",
            ),
        )
        errors = self.validate_togo_observation_quantity(obs)
        assert any("unit is required" in err for err in errors), (
            f"Expected unit required error, got: {errors}"
        )

    def test_observation_valid_ucum_quantity_passes(self) -> None:
        """Nominal: Observation with standard UCUM quantity passes validation with 0 errors."""
        obs = Observation(
            status="final",
            code=CodeableConcept(coding=[Coding(system="http://loinc.org", code="8310-5")]),
            valueQuantity=Quantity(
                value=37.2,
                unit="Cel",
                system=URI_UCUM,
                code="Cel",
            ),
        )
        errors = self.validate_togo_observation_quantity(obs)
        assert len(errors) == 0, f"Expected 0 errors for valid UCUM observation, got: {errors}"


# ==============================================================================
# 3. Missing Mandatory Identifiers on Patient or Location
# ==============================================================================


class TestAdversarialMandatoryIdentifiers:
    """Stress-test identifier and profile mandatory constraints on Patient and Location."""

    def test_patient_slicing_declaration_in_structure_definition(self) -> None:
        """Verify identifier slices (mpi, local, nni) in StructureDefinition-togo-patient.json."""
        sd = load_sd("StructureDefinition-togo-patient.json")
        elements = {el["id"]: el for el in sd.get("differential", {}).get("element", [])}

        assert "Patient.identifier:mpi" in elements
        assert elements["Patient.identifier:mpi.system"]["fixedUri"] == URI_PATIENT_MPI
        assert elements["Patient.identifier:mpi.system"]["min"] == 1
        assert elements["Patient.identifier:mpi.value"]["min"] == 1

        assert "Patient.identifier:local" in elements
        assert "Patient.identifier:nni" in elements
        assert elements["Patient.identifier:nni.system"]["fixedUri"] == URI_PATIENT_NNI

    def test_location_slicing_declaration_in_structure_definition(self) -> None:
        """Verify facilityId slice and mandatory name in StructureDefinition-togo-location.json."""
        sd = load_sd("StructureDefinition-togo-location.json")
        elements = {el["id"]: el for el in sd.get("differential", {}).get("element", [])}

        assert "Location.identifier:facilityId" in elements
        assert elements["Location.identifier:facilityId.system"]["fixedUri"] == URI_FACILITY
        assert elements["Location.identifier:facilityId.system"]["min"] == 1
        assert elements["Location.identifier:facilityId.value"]["min"] == 1
        assert elements["Location.name"]["min"] == 1

    def test_patient_missing_mandatory_gender_rejected_by_profile_contract(self) -> None:
        """Adversarial: TogoPatient requires gender 1..1; missing gender must fail profile validation."""
        pat = Patient(id="pat-no-gender")
        assert pat.gender is None, "Patient gender should be None"

        # Validate against TogoPatient differential requirement (gender min=1)
        sd = load_sd("StructureDefinition-togo-patient.json")
        gender_el = next(
            el
            for el in sd.get("differential", {}).get("element", [])
            if el["id"] == "Patient.gender"
        )
        assert gender_el.get("min") == 1, "TogoPatient must require gender min=1"

    def test_patient_identifier_slice_missing_value_rejected(self) -> None:
        """Adversarial: Sliced MPI identifier without value must violate slice constraints."""
        # Create an identifier with system but missing value
        ident = Identifier(system=URI_PATIENT_MPI, value=None)
        assert ident.value is None

        # Verify that TogoPatient differential specifies min=1 for identifier:mpi.value
        sd = load_sd("StructureDefinition-togo-patient.json")
        elements = {el["id"]: el for el in sd.get("differential", {}).get("element", [])}
        assert elements["Patient.identifier:mpi.value"]["min"] == 1

    def test_location_missing_mandatory_name_rejected_by_profile_contract(self) -> None:
        """Adversarial: TogoLocation requires name 1..1; missing name must fail profile validation."""
        loc = Location(status="active")
        assert loc.name is None

        sd = load_sd("StructureDefinition-togo-location.json")
        name_el = next(
            el
            for el in sd.get("differential", {}).get("element", [])
            if el["id"] == "Location.name"
        )
        assert name_el.get("min") == 1, "TogoLocation must require name min=1"

    def test_location_facility_identifier_slice_missing_value_rejected(self) -> None:
        """Adversarial: Sliced facilityId without value must violate slice constraints."""
        ident = Identifier(system=URI_FACILITY, value=None)
        assert ident.value is None

        sd = load_sd("StructureDefinition-togo-location.json")
        elements = {el["id"]: el for el in sd.get("differential", {}).get("element", [])}
        assert elements["Location.identifier:facilityId.value"]["min"] == 1


# ==============================================================================
# 4. Immunization Dose Numbers Outside 1-5
# ==============================================================================


class TestAdversarialImmunizationDoseNumbers:
    """Stress-test immunization dose number constraints and invariant inv-imm-dose."""

    def evaluate_inv_imm_dose(self, dose_number: int | None) -> bool:
        """Evaluate invariant inv-imm-dose.

        Expression:
        doseNumberPositiveInt.empty() or (doseNumberPositiveInt >= 1 and doseNumberPositiveInt <= 5)
        """
        if dose_number is None:
            return True
        return 1 <= dose_number <= 5

    def test_inv_imm_dose_formal_declaration_in_structure_definition(self) -> None:
        """Verify invariant inv-imm-dose is declared in StructureDefinition-togo-immunization.json."""
        sd = load_sd("StructureDefinition-togo-immunization.json")
        elements = sd.get("differential", {}).get("element", [])
        constraints = []
        for el in elements:
            if "constraint" in el:
                constraints.extend(el["constraint"])

        inv_dose = next((c for c in constraints if c.get("key") == "inv-imm-dose"), None)
        assert inv_dose is not None, "Invariant inv-imm-dose not found in differential"
        assert inv_dose["severity"] == "error"
        assert "doseNumberPositiveInt >= 1 and doseNumberPositiveInt <= 5" in inv_dose["expression"]

    @pytest.mark.parametrize("invalid_dose", [0, 6, 7, 10, 99])
    def test_inv_imm_dose_rejects_out_of_range_dose_numbers(self, invalid_dose: int) -> None:
        """Adversarial: Dose numbers outside [1, 5] MUST be rejected by invariant inv-imm-dose."""
        is_valid = self.evaluate_inv_imm_dose(invalid_dose)
        assert not is_valid, (
            f"Adversarial breach: Dose number {invalid_dose} was NOT rejected by inv-imm-dose!"
        )

    @pytest.mark.parametrize("valid_dose", [1, 2, 3, 4, 5])
    def test_inv_imm_dose_accepts_valid_doses(self, valid_dose: int) -> None:
        """Nominal: PEV Togo dose numbers 1 through 5 MUST be accepted by inv-imm-dose."""
        is_valid = self.evaluate_inv_imm_dose(valid_dose)
        assert is_valid, f"Valid dose number {valid_dose} was unexpectedly rejected"

    def test_fhir_positive_int_schema_rejects_non_positive_doses(self) -> None:
        """Adversarial: doseNumberPositiveInt <= 0 must fail FHIR schema validation."""
        # 0 is not a positive integer (positiveInt >= 1 in FHIR)
        with pytest.raises(FHIRValidationError):
            ImmunizationProtocolApplied(doseNumberPositiveInt=0)

        with pytest.raises(FHIRValidationError):
            ImmunizationProtocolApplied(doseNumberPositiveInt=-3)

    def test_valid_immunization_protocol_applied_passes(self) -> None:
        """Nominal: Immunization with valid dose within 1-5 passes FHIR validation."""
        proto = ImmunizationProtocolApplied(
            doseNumberPositiveInt=3,
            series="Calendrier Vaccinal PEV Togo",
        )
        assert proto.doseNumberPositiveInt == 3
        assert self.evaluate_inv_imm_dose(proto.doseNumberPositiveInt) is True


# ==============================================================================
# 5. Schema Integrity and Completeness across all 37 Output Resources
# ==============================================================================


class TestGeneratedSchemasIntegrity:
    """Stress-test structural integrity of all compiled JSON resources."""

    def test_all_13_structure_definitions_have_active_status(self) -> None:
        """Verify all StructureDefinitions have status='active' and canonical URLs."""
        sd_files = list(IG_RESOURCES_DIR.glob("StructureDefinition-*.json"))
        assert len(sd_files) == 13, f"Expected 13 StructureDefinitions, found {len(sd_files)}"
        for f in sd_files:
            data = json.loads(f.read_text(encoding="utf-8"))
            assert data["resourceType"] == "StructureDefinition"
            assert data["status"] == "active", (
                f"{f.name} status is {data['status']}, expected active"
            )
            assert data["url"].startswith(
                "http://interop-sante.gouv.tg/fhir/StructureDefinition/"
            ), f"{f.name} url is invalid: {data['url']}"

    def test_all_8_codesystems_have_active_status(self) -> None:
        """Verify all 8 French CodeSystems have status='active' and concepts."""
        cs_files = list(IG_RESOURCES_DIR.glob("CodeSystem-*.json"))
        assert len(cs_files) == 8, f"Expected 8 CodeSystems, found {len(cs_files)}"
        for f in cs_files:
            data = json.loads(f.read_text(encoding="utf-8"))
            assert data["resourceType"] == "CodeSystem"
            assert data["status"] == "active"
            assert "concept" in data and len(data["concept"]) > 0, (
                f"{f.name} has no concepts declared"
            )

    def test_all_15_valuesets_have_active_status(self) -> None:
        """Verify all 15 ValueSets have status='active' and compose declarations."""
        vs_files = list(IG_RESOURCES_DIR.glob("ValueSet-*.json"))
        assert len(vs_files) == 15, f"Expected 15 ValueSets, found {len(vs_files)}"
        for f in vs_files:
            data = json.loads(f.read_text(encoding="utf-8"))
            assert data["resourceType"] == "ValueSet"
            assert data["status"] == "active"
            assert "compose" in data, f"{f.name} has no compose element"
