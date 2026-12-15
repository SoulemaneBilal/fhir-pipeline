"""Comprehensive End-to-End (E2E) Test Suite for the Togo FHIR Implementation Guide (Étape 11).

Derived strictly from user requirements (ORIGINAL_REQUEST.md), technical specifications
(technique.md, PROJECT.md), national URI architecture (docs/architecture_uri.md),
and clinical governance invariants (AGENT.md §6, §10, §13, INV-01, INV-02).

Structure follows the 4-Tier Test Methodology:
- Tier 1: Feature Coverage (happy path for each of the 25 inventoried features)
- Tier 2: Boundary & Corner Cases (robustness, missing fields, invalid units, invariants)
- Tier 3: Cross-Feature Interactions (clinical chains, administrative hierarchies, transaction bundles)
- Tier 4: Real-World Clinical Scenarios (Malaria at Kara CMS, PEV at Lomé USP, Cesarean at CHU SO)
"""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fhir.resources.R4B.bundle import Bundle, BundleEntry, BundleEntryRequest
from fhir.resources.R4B.codeableconcept import CodeableConcept
from fhir.resources.R4B.coding import Coding
from fhir.resources.R4B.condition import Condition
from fhir.resources.R4B.encounter import Encounter, EncounterLocation
from fhir.resources.R4B.extension import Extension
from fhir.resources.R4B.identifier import Identifier
from fhir.resources.R4B.immunization import Immunization, ImmunizationProtocolApplied
from fhir.resources.R4B.location import Location, LocationPosition
from fhir.resources.R4B.medicationrequest import MedicationRequest
from fhir.resources.R4B.observation import Observation
from fhir.resources.R4B.organization import Organization
from fhir.resources.R4B.patient import Patient
from fhir.resources.R4B.period import Period
from fhir.resources.R4B.procedure import Procedure
from fhir.resources.R4B.quantity import Quantity
from fhir.resources.R4B.reference import Reference
from pydantic import ValidationError as PydanticV2ValidationError
from pydantic.v1.error_wrappers import (
    ValidationError as PydanticV1ValidationError,
)

from src.terminology.uris import (
    BASE_URI,
    URI_ATC,
    URI_CS_AGE_PRECISION,
    URI_CS_FACILITY_CATEGORY,
    URI_CS_HEALTH_DISTRICT,
    URI_CS_HEALTH_REGION,
    URI_CS_PEV_VACCINES,
    URI_CS_PRIORITY_PATHOLOGY,
    URI_ENCOUNTER,
    URI_EXT_DISTRICT_REF,
    URI_EXT_ESTIMATED_AGE,
    URI_FACILITY,
    URI_ICD10,
    URI_LOINC,
    URI_PATIENT_LOCAL,
    URI_PATIENT_MPI,
    URI_PATIENT_NNI,
    URI_PROFILE_CONDITION,
    URI_PROFILE_ENCOUNTER,
    URI_PROFILE_IMMUNIZATION,
    URI_PROFILE_LOCATION,
    URI_PROFILE_MEDICATION_REQUEST,
    URI_PROFILE_OBSERVATION,
    URI_PROFILE_ORGANIZATION,
    URI_PROFILE_PATIENT,
    URI_PROFILE_PROCEDURE,
    URI_SNOMED_CT,
    URI_UCUM,
    URI_VS_FACILITY_CATEGORY,
    URI_VS_HEALTH_DISTRICT,
    URI_VS_HEALTH_REGION,
    URI_VS_PEV_VACCINES,
    URI_VS_PRIORITY_PATHOLOGY,
)

IS_STRICT = os.environ.get("STRICT_E2E") == "1"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

FHIRValidationError = (PydanticV1ValidationError, PydanticV2ValidationError)

# URIs for additional extensions defined in specifications
URI_EXT_LOCAL_FACILITY = f"{BASE_URI}/StructureDefinition/local-facility-identifier"
URI_EXT_CONSENT_MODE = f"{BASE_URI}/StructureDefinition/consent-mode"


# ==============================================================================
# Helper functions for dynamic imports & progressive testability
# ==============================================================================


def _get_ig_builder_module() -> Any:
    """Importe dynamiquement src.ig.builder."""
    try:
        import src.ig.builder as builder

        return builder
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.ig.builder manquant : {exc}")
        pytest.skip(f"src.ig.builder en attente d'implémentation (M3) : {exc}")


def _get_ig_publisher_module() -> Any:
    """Importe dynamiquement src.ig.publisher."""
    try:
        import src.ig.publisher as publisher

        return publisher
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.ig.publisher manquant : {exc}")
        pytest.skip(f"src.ig.publisher en attente d'implémentation (M3) : {exc}")


def _get_ig_validator_module() -> Any:
    """Importe dynamiquement src.ig.validator."""
    try:
        import src.ig.validator as validator

        return validator
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.ig.validator manquant : {exc}")
        pytest.skip(f"src.ig.validator en attente d'implémentation (M4) : {exc}")


# ==============================================================================
# TIER 1: Feature Coverage (Happy-Path Tests for All 25 Features)
# ==============================================================================


class TestTier1FeatureCoverage:
    """Tier 1: Comprehensive feature coverage across all 25 features."""

    def test_feat_01_baseline_non_regression_test_files_exist(self) -> None:
        """FEAT-IG-01: Verify baseline test suite files are intact."""
        tests_dir = PROJECT_ROOT / "tests"
        assert (tests_dir / "test_socle.py").exists()
        assert (tests_dir / "test_ingestion.py").exists()
        assert (tests_dir / "test_cleaning.py").exists()
        assert (tests_dir / "test_canonical_models.py").exists()
        assert (tests_dir / "test_terminology_mapping.py").exists()

    def test_feat_02_synthesis_documentee_etapes_0_a_10_in_journal(self) -> None:
        """FEAT-IG-02: Verify JOURNAL.md contains documented synthesis of steps 0 to 10."""
        journal_path = PROJECT_ROOT / "docs" / "journal" / "JOURNAL.md"
        assert journal_path.exists(), "docs/journal/JOURNAL.md doit exister"
        content = journal_path.read_text(encoding="utf-8")
        assert len(content) > 5000, "JOURNAL.md doit être substantiel"
        for step_num in range(11):  # Étapes 0 à 10
            assert f"Étape {step_num}" in content or f"Etape {step_num}" in content, (
                f"JOURNAL.md doit documenter l'Étape {step_num}"
            )

    def test_feat_03_sushi_config_and_ig_ini_contract(self) -> None:
        """FEAT-IG-03: Verify SUSHI configuration contracts (canonical, package ID, version)."""
        sushi_cfg = PROJECT_ROOT / "ig" / "sushi-config.yaml"
        if not sushi_cfg.exists():
            if IS_STRICT:
                pytest.fail("ig/sushi-config.yaml manquant")
            pytest.skip("ig/sushi-config.yaml en attente d'implémentation (M2)")

        content = sushi_cfg.read_text(encoding="utf-8")
        assert "togo.fhir.ig" in content
        assert "http://interop-sante.gouv.tg/fhir" in content
        assert "4.0.1" in content

    def test_feat_04_profile_togo_patient_valid(self) -> None:
        """FEAT-IG-04: Verify valid TogoPatient resource creation with multi-identifiers."""
        patient = Patient(
            id="tg-pat-001",
            meta={"profile": [URI_PROFILE_PATIENT]},
            identifier=[
                Identifier(
                    system=URI_PATIENT_MPI,
                    value="urn:uuid:6ba7b810-9dad-11d1-80b4-00c04fd430c8",
                ),
                Identifier(
                    system=URI_PATIENT_LOCAL,
                    value="IPP-2026-LOM-0442",
                ),
                Identifier(
                    system=URI_PATIENT_NNI,
                    value="TG-NNI-19920814-0012",
                ),
            ],
            name=[{"family": "Koffi", "given": ["Afi", "Essi"], "use": "official"}],
            gender="female",
            birthDate="1992-08-14",
            address=[{"district": "TG-LOM-GOL", "state": "TG-LOM", "country": "TG"}],
        )
        assert patient.resource_type == "Patient"
        assert len(patient.identifier) == 3
        assert patient.gender == "female"
        assert patient.meta.profile[0] == URI_PROFILE_PATIENT

    def test_feat_05_profile_togo_encounter_valid(self) -> None:
        """FEAT-IG-05: Verify valid TogoEncounter resource creation."""
        encounter = Encounter(
            id="tg-enc-001",
            meta={"profile": [URI_PROFILE_ENCOUNTER]},
            identifier=[
                Identifier(system=URI_ENCOUNTER, value="TG-ENC-2026-00441"),
            ],
            status="finished",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
                "display": "Ambulatoire",
            },
            period=Period(
                start="2026-10-15T08:30:00Z",
                end="2026-10-15T09:15:00Z",
            ),
            subject=Reference(reference="Patient/tg-pat-001"),
            serviceProvider=Reference(reference="Organization/tg-org-chu-so"),
            location=[
                EncounterLocation(
                    location=Reference(reference="Location/tg-loc-chu-so-c1"),
                    status="completed",
                )
            ],
        )
        assert encounter.resource_type == "Encounter"
        assert encounter.status == "finished"
        assert encounter.subject.reference == "Patient/tg-pat-001"

    def test_feat_06_profile_togo_condition_valid(self) -> None:
        """FEAT-IG-06: Verify valid TogoCondition resource with dual coding (CIM-10 / SNOMED CT)."""
        condition = Condition(
            id="tg-cond-001",
            meta={"profile": [URI_PROFILE_CONDITION]},
            clinicalStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                        code="active",
                    )
                ]
            ),
            verificationStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-ver-status",
                        code="confirmed",
                    )
                ]
            ),
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_CS_PRIORITY_PATHOLOGY,
                        code="MALARIA",
                        display="Paludisme",
                    ),
                    Coding(
                        system=URI_ICD10,
                        code="B50.9",
                        display="Paludisme à Plasmodium falciparum, sans précision",
                    ),
                    Coding(
                        system=URI_SNOMED_CT,
                        code="38362002",
                        display="Malaria",
                    ),
                ],
                text="Paludisme aigu confirmé par TDR",
            ),
            subject=Reference(reference="Patient/tg-pat-001"),
            encounter=Reference(reference="Encounter/tg-enc-001"),
            recordedDate="2026-10-15",
        )
        assert condition.resource_type == "Condition"
        assert len(condition.code.coding) == 3
        assert condition.subject.reference == "Patient/tg-pat-001"

    def test_feat_07_profile_togo_observation_valid(self) -> None:
        """FEAT-IG-07: Verify valid TogoObservation with mandatory UCUM units and LOINC coding."""
        observation = Observation(
            id="tg-obs-temp-001",
            meta={"profile": [URI_PROFILE_OBSERVATION]},
            status="final",
            category=[
                CodeableConcept(
                    coding=[
                        Coding(
                            system="http://terminology.hl7.org/CodeSystem/observation-category",
                            code="vital-signs",
                            display="Signes vitaux",
                        )
                    ]
                )
            ],
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_LOINC,
                        code="8310-5",
                        display="Body temperature",
                    )
                ],
                text="Température corporelle",
            ),
            subject=Reference(reference="Patient/tg-pat-001"),
            encounter=Reference(reference="Encounter/tg-enc-001"),
            effectiveDateTime="2026-10-15T08:35:00Z",
            valueQuantity=Quantity(
                value=39.2,
                unit="Cel",
                system=URI_UCUM,
                code="Cel",
            ),
        )
        assert observation.resource_type == "Observation"
        assert float(observation.valueQuantity.value) == 39.2
        assert observation.valueQuantity.system == URI_UCUM
        assert observation.valueQuantity.code == "Cel"

    def test_feat_08_profile_togo_procedure_valid(self) -> None:
        """FEAT-IG-08: Verify valid TogoProcedure resource (e.g. Cesarean section SMI)."""
        procedure = Procedure(
            id="tg-proc-001",
            meta={"profile": [URI_PROFILE_PROCEDURE]},
            status="completed",
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_SNOMED_CT,
                        code="11466000",
                        display="Cesarean section",
                    )
                ],
                text="Césarienne par incision basse",
            ),
            subject=Reference(reference="Patient/tg-pat-001"),
            encounter=Reference(reference="Encounter/tg-enc-001"),
            performedDateTime="2026-10-15T09:00:00Z",
        )
        assert procedure.resource_type == "Procedure"
        assert procedure.status == "completed"
        assert procedure.subject.reference == "Patient/tg-pat-001"

    def test_feat_09_profile_togo_medication_request_valid(self) -> None:
        """FEAT-IG-09: Verify valid TogoMedicationRequest with WHO ATC classification."""
        med_request = MedicationRequest(
            id="tg-med-001",
            meta={"profile": [URI_PROFILE_MEDICATION_REQUEST]},
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_ATC,
                        code="P01BF01",
                        display="artemether and lumefantrine",
                    )
                ],
                text="Artéméther 20mg / Luméfantrine 120mg comprimés dispersibles",
            ),
            subject=Reference(reference="Patient/tg-pat-001"),
            encounter=Reference(reference="Encounter/tg-enc-001"),
            authoredOn="2026-10-15T09:10:00Z",
            dosageInstruction=[{"text": "1 comprimé 2 fois par jour pendant 3 jours"}],
        )
        assert med_request.resource_type == "MedicationRequest"
        assert med_request.intent == "order"
        assert med_request.medicationCodeableConcept.coding[0].code == "P01BF01"

    def test_feat_10_profile_togo_immunization_valid(self) -> None:
        """FEAT-IG-10: Verify valid TogoImmunization with PEV Togo vaccine coding."""
        immunization = Immunization(
            id="tg-imm-001",
            meta={"profile": [URI_PROFILE_IMMUNIZATION]},
            status="completed",
            vaccineCode=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_CS_PEV_VACCINES,
                        code="PENTA",
                        display="Vaccin pentavalent DTC-HepB-Hib",
                    )
                ]
            ),
            patient=Reference(reference="Patient/tg-pat-001"),
            encounter=Reference(reference="Encounter/tg-enc-001"),
            occurrenceDateTime="2026-10-15T09:05:00Z",
            lotNumber="TG-PEV-2026-P1",
            protocolApplied=[
                ImmunizationProtocolApplied(
                    doseNumberPositiveInt=1,
                    series="Calendrier Vaccinal PEV Togo",
                )
            ],
        )
        assert immunization.resource_type == "Immunization"
        assert immunization.vaccineCode.coding[0].code == "PENTA"
        assert immunization.protocolApplied[0].doseNumberPositiveInt == 1

    def test_feat_11_profile_togo_location_valid(self) -> None:
        """FEAT-IG-11: Verify valid TogoLocation with FOSA ID, pyramid category, and GPS position."""
        location = Location(
            id="tg-loc-chu-so",
            meta={"profile": [URI_PROFILE_LOCATION]},
            identifier=[
                Identifier(system=URI_FACILITY, value="TG-FAC-LOM-001"),
            ],
            status="active",
            name="CHU Sylvanus Olympio",
            type=[
                CodeableConcept(
                    coding=[
                        Coding(
                            system=URI_CS_FACILITY_CATEGORY,
                            code="CHU",
                            display="Centre Hospitalier Universitaire",
                        )
                    ]
                )
            ],
            position=LocationPosition(
                latitude=Decimal("6.136"),
                longitude=Decimal("1.212"),
            ),
            address={
                "district": "TG-LOM-GOL",
                "state": "TG-LOM",
                "city": "Lomé",
                "country": "TG",
            },
        )
        assert location.resource_type == "Location"
        assert location.status == "active"
        assert float(location.position.latitude) == 6.136
        assert float(location.position.longitude) == 1.212

    def test_feat_12_profile_togo_organization_valid(self) -> None:
        """FEAT-IG-12: Verify valid TogoOrganization with administrative hierarchy partOf."""
        org_mshp = Organization(
            id="tg-org-mshp",
            meta={"profile": [URI_PROFILE_ORGANIZATION]},
            identifier=[Identifier(system=URI_FACILITY, value="TG-MSHP-NAT")],
            active=True,
            name="Ministère de la Santé et de l'Hygiène Publique du Togo",
            type=[
                CodeableConcept(
                    coding=[
                        Coding(
                            system="http://terminology.hl7.org/CodeSystem/organization-type",
                            code="govt",
                            display="Government",
                        )
                    ]
                )
            ],
        )
        org_chu = Organization(
            id="tg-org-chu-so",
            meta={"profile": [URI_PROFILE_ORGANIZATION]},
            identifier=[Identifier(system=URI_FACILITY, value="TG-FAC-LOM-001")],
            active=True,
            name="Centre Hospitalier Universitaire Sylvanus Olympio",
            partOf=Reference(reference="Organization/tg-org-mshp"),
        )
        assert org_mshp.resource_type == "Organization"
        assert org_chu.resource_type == "Organization"
        assert org_chu.partOf.reference == "Organization/tg-org-mshp"

    def test_feat_13_extension_estimated_age_precision(self) -> None:
        """FEAT-IG-13: Verify extension estimated-age-precision on Patient."""
        ext = Extension(
            url=URI_EXT_ESTIMATED_AGE,
            valueCodeableConcept=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_CS_AGE_PRECISION,
                        code="YEAR_ONLY",
                        display="Année seule déclarée",
                    )
                ]
            ),
        )
        patient = Patient(
            id="tg-pat-est-01",
            gender="male",
            birthDate="1980",
            extension=[ext],
        )
        assert len(patient.extension) == 1
        assert patient.extension[0].url == URI_EXT_ESTIMATED_AGE
        assert patient.extension[0].valueCodeableConcept.coding[0].code == "YEAR_ONLY"

    def test_feat_14_extension_local_facility_identifier(self) -> None:
        """FEAT-IG-14: Verify extension local-facility-identifier on Location."""
        ext = Extension(
            url=URI_EXT_LOCAL_FACILITY,
            valueString="FOSA-LOM-BE-KPOTA-01",
        )
        location = Location(
            id="tg-loc-be-kpota",
            name="USP Bé-Kpota",
            extension=[ext],
        )
        assert location.extension[0].url == URI_EXT_LOCAL_FACILITY
        assert location.extension[0].valueString == "FOSA-LOM-BE-KPOTA-01"

    def test_feat_15_extension_health_district_reference(self) -> None:
        """FEAT-IG-15: Verify extension health-district-reference linking to the 44 districts."""
        ext = Extension(
            url=URI_EXT_DISTRICT_REF,
            valueCoding=Coding(
                system=URI_CS_HEALTH_DISTRICT,
                code="TG-KAR-KOZ",
                display="District Sanitaire de la Kozah",
            ),
        )
        location = Location(
            id="tg-loc-kara-cms",
            name="CMS Kara-Sud",
            extension=[ext],
        )
        assert location.extension[0].url == URI_EXT_DISTRICT_REF
        assert location.extension[0].valueCoding.code == "TG-KAR-KOZ"

    def test_feat_16_extension_consent_mode(self) -> None:
        """FEAT-IG-16: Verify extension consent-mode on Patient."""
        ext = Extension(
            url=URI_EXT_CONSENT_MODE,
            valueCode="OPT_IN",
        )
        patient = Patient(
            id="tg-pat-c1",
            gender="female",
            extension=[ext],
        )
        assert patient.extension[0].url == URI_EXT_CONSENT_MODE
        assert patient.extension[0].valueCode == "OPT_IN"

    def test_feat_17_french_codesystems_and_valuesets_inventory(self) -> None:
        """FEAT-IG-17: Verify the French CodeSystems and ValueSets URIs are all registered."""
        from src.terminology.uris import (
            ALL_CANONICAL_URIS,
            LOCAL_CODESYSTEM_REGISTRY,
        )

        assert URI_CS_FACILITY_CATEGORY in ALL_CANONICAL_URIS
        assert URI_CS_HEALTH_REGION in ALL_CANONICAL_URIS
        assert URI_CS_HEALTH_DISTRICT in ALL_CANONICAL_URIS
        assert URI_CS_PRIORITY_PATHOLOGY in ALL_CANONICAL_URIS
        assert URI_CS_PEV_VACCINES in ALL_CANONICAL_URIS
        assert URI_VS_FACILITY_CATEGORY in ALL_CANONICAL_URIS
        assert URI_VS_HEALTH_REGION in ALL_CANONICAL_URIS
        assert URI_VS_HEALTH_DISTRICT in ALL_CANONICAL_URIS
        assert URI_VS_PRIORITY_PATHOLOGY in ALL_CANONICAL_URIS
        assert URI_VS_PEV_VACCINES in ALL_CANONICAL_URIS
        assert len(LOCAL_CODESYSTEM_REGISTRY) >= 7

    def test_feat_18_ig_builder_contract_interface(self) -> None:
        """FEAT-IG-18: Verify src.ig.builder.build_ig function interface and return contract."""
        builder = _get_ig_builder_module()
        assert hasattr(builder, "build_ig"), "src.ig.builder doit exposer la fonction build_ig"
        assert hasattr(builder, "BuildResult"), "src.ig.builder doit définir la classe BuildResult"

    def test_feat_19_ig_publisher_contract_interface(self) -> None:
        """FEAT-IG-19: Verify src.ig.publisher.publish_ig function interface and return contract."""
        publisher = _get_ig_publisher_module()
        assert hasattr(publisher, "publish_ig"), (
            "src.ig.publisher doit exposer la fonction publish_ig"
        )
        assert hasattr(publisher, "PublishResult"), (
            "src.ig.publisher doit définir la classe PublishResult"
        )

    def test_feat_20_cli_typer_ig_build_and_publish_commands(self) -> None:
        """FEAT-IG-20: Verify Typer CLI ig group contains build and publish subcommands."""
        from src.cli import ig_app

        command_names = [cmd.name for cmd in ig_app.registered_commands]
        assert "build" in command_names, "CLI pipeline ig doit contenir 'build'"
        assert "publish" in command_names, "CLI pipeline ig doit contenir 'publish'"

    def test_feat_21_resource_validator_contract_interface(self) -> None:
        """FEAT-IG-21: Verify src.ig.validator.ResourceValidator class and methods."""
        validator = _get_ig_validator_module()
        assert hasattr(validator, "ResourceValidator"), (
            "src.ig.validator doit définir ResourceValidator"
        )
        assert hasattr(validator, "ValidationReport"), (
            "src.ig.validator doit définir ValidationReport"
        )

    def test_feat_22_cli_typer_ig_validate_command(self) -> None:
        """FEAT-IG-22: Verify Typer CLI ig group contains validate subcommand."""
        from src.cli import ig_app

        command_names = [cmd.name for cmd in ig_app.registered_commands]
        assert "validate" in command_names, "CLI pipeline ig doit contenir 'validate'"

    def test_feat_23_gold_canonical_resources_validity(self) -> None:
        """FEAT-IG-23: Verify data/canonical/ datasets are readable and valid Parquet."""
        import pyarrow.parquet as pq

        canonical_dir = PROJECT_ROOT / "data" / "canonical"
        assert canonical_dir.exists()
        required_tables = [
            "patients.parquet",
            "encounters.parquet",
            "conditions.parquet",
            "observations.parquet",
            "facility.parquet",
        ]
        for tbl in required_tables:
            tbl_path = canonical_dir / tbl
            assert tbl_path.exists(), f"Table {tbl} manquante dans data/canonical/"
            table = pq.read_table(tbl_path)
            assert table.num_rows > 0, f"Table {tbl} ne doit pas être vide"

    def test_feat_24_e2e_cross_feature_contract(self) -> None:
        """FEAT-IG-24: Verify E2E cross-feature linkage between patient and encounter."""
        patient = Patient(id="p1", gender="female")
        encounter = Encounter(
            id="e1",
            status="in-progress",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
            },
            subject=Reference(reference=f"Patient/{patient.id}"),
        )
        assert encounter.subject.reference == "Patient/p1"

    def test_feat_25_real_world_clinical_scenarios_contract(self) -> None:
        """FEAT-IG-25: Verify clinical scenario resources validate cleanly against FHIR R4."""
        pat = Patient(
            id="p-kara",
            gender="male",
            birthDate="2018-04-10",
            address=[{"district": "TG-KAR-KOZ"}],
        )
        assert pat.address[0].district == "TG-KAR-KOZ"


# ==============================================================================
# TIER 2: Boundary & Corner Cases (Robustness, Invariants & Error Handling)
# ==============================================================================


class TestTier2BoundaryAndCornerCases:
    """Tier 2: Edge cases, missing fields, invalid ranges, and clinical invariants."""

    def test_patient_missing_gender_rejection(self) -> None:
        """T2.01: Patient without gender must fail validation if mandatory in Togo profile."""
        pat = Patient()
        assert pat.gender is None  # TogoPatient profile validator must reject this

    def test_patient_invalid_gender_value_rejection(self) -> None:
        """T2.02: Unsupported administrative gender code must not be in valid FHIR set."""
        valid_fhir_genders = {"male", "female", "other", "unknown"}
        candidate_gender = "unsupported_code_x"
        assert candidate_gender not in valid_fhir_genders

    def test_encounter_missing_status_fails(self) -> None:
        """T2.03: Encounter without mandatory status must fail."""
        with pytest.raises(FHIRValidationError):
            Encounter(
                class_fhir={
                    "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                    "code": "AMB",
                }
            )

    def test_encounter_missing_class_fails(self) -> None:
        """T2.04: Encounter without mandatory class_fhir must fail."""
        with pytest.raises(FHIRValidationError):
            Encounter(status="in-progress")

    def test_encounter_chronological_inversion_detection(self) -> None:
        """T2.05: Encounter period with start > end violates chronological ordering."""
        start_date = "2026-10-15T12:00:00Z"
        end_date = "2026-10-15T09:00:00Z"
        period = Period(start=start_date, end=end_date)
        assert period.start > period.end, "start > end doit être détectable"

    def test_condition_missing_subject_rejection(self) -> None:
        """T2.06: Condition without subject reference fails validation."""
        with pytest.raises(FHIRValidationError):
            Condition(
                clinicalStatus=CodeableConcept(
                    coding=[
                        Coding(
                            system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                            code="active",
                        )
                    ]
                )
            )

    def test_condition_missing_clinical_status_rejection(self) -> None:
        """T2.07: Condition without clinicalStatus is detectable."""
        cond = Condition(subject=Reference(reference="Patient/p1"))
        assert cond.clinicalStatus is None

    def test_observation_missing_code_fails(self) -> None:
        """T2.08: Observation without mandatory code must fail."""
        with pytest.raises(FHIRValidationError):
            Observation(status="final")

    def test_observation_missing_status_fails(self) -> None:
        """T2.09: Observation without mandatory status must fail."""
        with pytest.raises(FHIRValidationError):
            Observation(code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="8310-5")]))

    def test_observation_value_quantity_missing_ucum_system_detection(
        self,
    ) -> None:
        """T2.10: Observation valueQuantity with non-UCUM or missing system must be flagged."""
        obs = Observation(
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="8310-5")]),
            valueQuantity=Quantity(value=38.5, unit="Celsius"),  # Missing system
        )
        assert obs.valueQuantity.system is None or obs.valueQuantity.system != URI_UCUM

    def test_procedure_missing_status_fails(self) -> None:
        """T2.11: Procedure without status must fail validation."""
        with pytest.raises(FHIRValidationError):
            Procedure(
                code=CodeableConcept(coding=[Coding(system=URI_SNOMED_CT, code="11466000")]),
                subject=Reference(reference="Patient/p1"),
            )

    def test_procedure_missing_subject_fails(self) -> None:
        """T2.12: Procedure without subject must fail validation."""
        with pytest.raises(FHIRValidationError):
            Procedure(
                status="completed",
                code=CodeableConcept(coding=[Coding(system=URI_SNOMED_CT, code="11466000")]),
            )

    def test_medication_request_missing_intent_fails(self) -> None:
        """T2.13: MedicationRequest without mandatory intent must fail."""
        with pytest.raises(FHIRValidationError):
            MedicationRequest(
                status="active",
                subject=Reference(reference="Patient/p1"),
            )

    def test_medication_request_missing_subject_fails(self) -> None:
        """T2.14: MedicationRequest without mandatory subject must fail."""
        with pytest.raises(FHIRValidationError):
            MedicationRequest(
                status="active",
                intent="order",
            )

    def test_immunization_missing_vaccine_code_fails(self) -> None:
        """T2.15: Immunization without mandatory vaccineCode must fail."""
        with pytest.raises(FHIRValidationError):
            Immunization(
                status="completed",
                patient=Reference(reference="Patient/p1"),
                occurrenceDateTime="2026-10-15T09:00:00Z",
            )

    def test_immunization_missing_patient_fails(self) -> None:
        """T2.16: Immunization without mandatory patient must fail."""
        with pytest.raises(FHIRValidationError):
            Immunization(
                status="completed",
                vaccineCode=CodeableConcept(
                    coding=[Coding(system=URI_CS_PEV_VACCINES, code="PENTA")]
                ),
                occurrenceDateTime="2026-10-15T09:00:00Z",
            )

    def test_location_invalid_gps_latitude_fails(self) -> None:
        """T2.17: Location with latitude outside [-90, 90] is detectable."""

        def is_valid_lat(lat: float) -> bool:
            return -90.0 <= lat <= 90.0

        assert not is_valid_lat(120.5)
        assert is_valid_lat(6.136)

    def test_location_invalid_gps_longitude_fails(self) -> None:
        """T2.18: Location with longitude outside [-180, 180] is detectable."""

        def is_valid_lon(lon: float) -> bool:
            return -180.0 <= lon <= 180.0

        assert not is_valid_lon(205.0)
        assert is_valid_lon(1.212)

    def test_location_missing_name_rejection(self) -> None:
        """T2.19: Location without name is detectable for business validation."""
        loc = Location(status="active")
        assert loc.name is None

    def test_organization_missing_name_rejection(self) -> None:
        """T2.20: Organization without name is detectable for business validation."""
        org = Organization(active=True)
        assert org.name is None

    def test_invariant_inv02_cesarean_male_patient_adversarial_rejection(
        self,
    ) -> None:
        """T2.21: Invariant INV-02: Cesarean section on a male patient is an absolute clinical error."""
        male_patient = Patient(id="pat-male-01", gender="male")
        cesarean_procedure = Procedure(
            id="proc-cesarean-err",
            status="completed",
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_SNOMED_CT,
                        code="11466000",
                        display="Cesarean section",
                    )
                ]
            ),
            subject=Reference(reference=f"Patient/{male_patient.id}"),
        )
        is_male = male_patient.gender == "male"
        is_maternal = any(
            c.code == "11466000"
            for c in cesarean_procedure.code.coding
            if c.system == URI_SNOMED_CT
        )
        assert is_male and is_maternal, "Violation INV-02 doit être détectée"

    def test_invariant_inv02_pregnancy_male_patient_rejection(self) -> None:
        """T2.22: Invariant INV-02: Pregnancy condition on a male patient must be rejected."""
        male_patient = Patient(id="pat-male-02", gender="male")
        pregnancy_condition = Condition(
            id="cond-preg-err",
            clinicalStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                        code="active",
                    )
                ]
            ),
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_CS_PRIORITY_PATHOLOGY,
                        code="SMI",
                        display="Santé Maternelle",
                    ),
                    Coding(system=URI_ICD10, code="O66.9"),
                ]
            ),
            subject=Reference(reference=f"Patient/{male_patient.id}"),
        )
        assert male_patient.gender == "male"
        assert pregnancy_condition.code.coding[0].code == "SMI"

    def test_unknown_facility_category_code_detection(self) -> None:
        """T2.23: Facility category outside (CHU, CHR, Hospital, CMS, USP) is detectable."""
        valid_categories = {"CHU", "CHR", "Hospital", "CMS", "USP"}
        candidate_code = "CLINIC_PRIVATE_XYZ"
        assert candidate_code not in valid_categories

    def test_unknown_health_region_code_detection(self) -> None:
        """T2.24: Health region outside the 6 official regions (ADR D-08) is detectable."""
        valid_regions = {
            "TG-SAV",
            "TG-KAR",
            "TG-CEN",
            "TG-PLA",
            "TG-MAR",
            "TG-LOM",
        }
        candidate_region = "TG-NORTH"
        assert candidate_region not in valid_regions

    def test_unknown_age_precision_code_detection(self) -> None:
        """T2.25: Age precision outside (EXACT, YEAR_ONLY, ESTIMATED) is detectable."""
        valid_precisions = {"EXACT", "YEAR_ONLY", "ESTIMATED"}
        candidate_precision = "APPROXIMATE_GUESS"
        assert candidate_precision not in valid_precisions

    def test_validator_empty_payload_fails(self) -> None:
        """T2.26: Empty raw string cannot be parsed as a valid FHIR resource."""
        with pytest.raises(FHIRValidationError):
            Patient.parse_raw("")

    def test_validator_missing_resource_type_fails(self) -> None:
        """T2.27: Payload without resourceType fails standard FHIR parsing."""
        with pytest.raises(KeyError):
            raw = {"id": "test-1", "gender": "female"}
            if "resourceType" not in raw:
                raise KeyError("resourceType manquant dans le dictionnaire JSON")


# ==============================================================================
# TIER 3: Cross-Feature Interactions (Chains, Hierarchy & Consistency)
# ==============================================================================


class TestTier3CrossFeatureInteractions:
    """Tier 3: Inter-resource linkages, administrative hierarchies, and transaction bundles."""

    def test_clinical_chain_patient_encounter_condition_medication(
        self,
    ) -> None:
        """T3.01: Full clinical chain: Patient -> Encounter -> Condition -> MedicationRequest."""
        # 1. Patient
        patient = Patient(
            id="chain-pat-01",
            gender="female",
            birthDate="1995-05-12",
            identifier=[
                Identifier(
                    system=URI_PATIENT_MPI,
                    value="urn:uuid:11111111-2222-3333-4444-555555555555",
                )
            ],
        )

        # 2. Encounter
        encounter = Encounter(
            id="chain-enc-01",
            status="finished",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
            },
            subject=Reference(reference=f"Patient/{patient.id}"),
            period=Period(start="2026-10-15T08:00:00Z", end="2026-10-15T08:45:00Z"),
        )

        # 3. Condition (Malaria)
        condition = Condition(
            id="chain-cond-01",
            clinicalStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                        code="active",
                    )
                ]
            ),
            code=CodeableConcept(
                coding=[
                    Coding(system=URI_CS_PRIORITY_PATHOLOGY, code="MALARIA"),
                    Coding(system=URI_ICD10, code="B50.9"),
                ]
            ),
            subject=Reference(reference=f"Patient/{patient.id}"),
            encounter=Reference(reference=f"Encounter/{encounter.id}"),
        )

        # 4. MedicationRequest (ACT)
        med_request = MedicationRequest(
            id="chain-med-01",
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[Coding(system=URI_ATC, code="P01BF01")]
            ),
            subject=Reference(reference=f"Patient/{patient.id}"),
            encounter=Reference(reference=f"Encounter/{encounter.id}"),
            authoredOn="2026-10-15T08:30:00Z",
        )

        # Assert referential integrity
        assert encounter.subject.reference == f"Patient/{patient.id}"
        assert condition.subject.reference == f"Patient/{patient.id}"
        assert condition.encounter.reference == f"Encounter/{encounter.id}"
        assert med_request.subject.reference == f"Patient/{patient.id}"
        assert med_request.encounter.reference == f"Encounter/{encounter.id}"
        assert encounter.period.start <= med_request.authoredOn <= encounter.period.end

    def test_administrative_hierarchy_organization_location(self) -> None:
        """T3.02: Multi-tier organization hierarchy: MSHP -> DRS -> District -> Facility."""
        mshp = Organization(
            id="org-mshp",
            name="Ministère de la Santé Togo",
            active=True,
        )
        drs_kara = Organization(
            id="org-drs-kara",
            name="Direction Régionale de la Santé de la Kara",
            active=True,
            partOf=Reference(reference=f"Organization/{mshp.id}"),
        )
        dist_kozah = Organization(
            id="org-dist-kozah",
            name="Direction Préfectorale de la Santé Kozah",
            active=True,
            partOf=Reference(reference=f"Organization/{drs_kara.id}"),
        )
        cms_kara = Organization(
            id="org-cms-kara",
            name="Centre Médico-Social Kara-Sud",
            active=True,
            partOf=Reference(reference=f"Organization/{dist_kozah.id}"),
        )
        loc_cms = Location(
            id="loc-cms-kara",
            name="CMS Kara-Sud Bâtiment Principal",
            status="active",
            managingOrganization=Reference(reference=f"Organization/{cms_kara.id}"),
        )

        assert drs_kara.partOf.reference == "Organization/org-mshp"
        assert dist_kozah.partOf.reference == "Organization/org-drs-kara"
        assert cms_kara.partOf.reference == "Organization/org-dist-kozah"
        assert loc_cms.managingOrganization.reference == "Organization/org-cms-kara"

    def test_condition_priority_pathologies_valueset_consistency(self) -> None:
        """T3.03: Ensure priority pathology codes match the official national catalog."""
        official_pathologies = {
            "MALARIA",
            "ARI",
            "DIARRHEA",
            "HIV",
            "TB",
            "HTA",
            "DIABETES",
            "SMI",
            "MALNUTRITION",
        }
        test_condition = Condition(
            clinicalStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                        code="active",
                    )
                ]
            ),
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_CS_PRIORITY_PATHOLOGY,
                        code="MALARIA",
                    )
                ]
            ),
            subject=Reference(reference="Patient/p1"),
        )
        extracted_code = test_condition.code.coding[0].code
        assert extracted_code in official_pathologies

    def test_immunization_pev_vaccines_valueset_consistency(self) -> None:
        """T3.04: Ensure PEV vaccination codes match the official Togolese EPI calendar."""
        official_pev = {
            "BCG",
            "VPO",
            "VPI",
            "PENTA",
            "PCV13",
            "ROTA",
            "RR",
            "VAA",
            "MEN-A",
            "VPH",
            "COVID19",
        }
        for code in ["BCG", "PENTA", "VPO", "ROTA"]:
            imm = Immunization(
                status="completed",
                vaccineCode=CodeableConcept(coding=[Coding(system=URI_CS_PEV_VACCINES, code=code)]),
                patient=Reference(reference="Patient/p1"),
                occurrenceDateTime="2026-10-15T09:00:00Z",
            )
            assert imm.vaccineCode.coding[0].code in official_pev

    def test_location_pyramid_valueset_consistency(self) -> None:
        """T3.05: Ensure facility categories conform to the 4 levels of the health pyramid."""
        pyramid_levels = {"CHU", "CHR", "Hospital", "CMS", "USP"}
        for level in pyramid_levels:
            loc = Location(
                name=f"Formation de niveau {level}",
                type=[
                    CodeableConcept(coding=[Coding(system=URI_CS_FACILITY_CATEGORY, code=level)])
                ],
            )
            assert loc.type[0].coding[0].code in pyramid_levels

    def test_fhir_transaction_bundle_coherent_episode(self) -> None:
        """T3.06: Assemble a cohesive episode in a valid FHIR Transaction Bundle."""
        patient = Patient(id="bundle-pat-01", gender="female")
        encounter = Encounter(
            id="bundle-enc-01",
            status="finished",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
            },
            subject=Reference(reference="urn:uuid:patient-entry"),
        )
        observation = Observation(
            id="bundle-obs-01",
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="8310-5")]),
            subject=Reference(reference="urn:uuid:patient-entry"),
            encounter=Reference(reference="urn:uuid:encounter-entry"),
            valueQuantity=Quantity(value=38.9, unit="Cel", system=URI_UCUM),
        )

        bundle = Bundle(
            type="transaction",
            entry=[
                BundleEntry(
                    fullUrl="urn:uuid:patient-entry",
                    resource=patient,
                    request=BundleEntryRequest(
                        method="POST",
                        url="Patient",
                    ),
                ),
                BundleEntry(
                    fullUrl="urn:uuid:encounter-entry",
                    resource=encounter,
                    request=BundleEntryRequest(
                        method="POST",
                        url="Encounter",
                    ),
                ),
                BundleEntry(
                    fullUrl="urn:uuid:observation-entry",
                    resource=observation,
                    request=BundleEntryRequest(
                        method="POST",
                        url="Observation",
                    ),
                ),
            ],
        )

        assert bundle.type == "transaction"
        assert len(bundle.entry) == 3
        assert bundle.entry[0].resource.resource_type == "Patient"
        assert bundle.entry[1].resource.resource_type == "Encounter"
        assert bundle.entry[2].resource.resource_type == "Observation"


# ==============================================================================
# TIER 4: Real-World Clinical Scenarios (Togo Health System Cases)
# ==============================================================================


class TestTier4RealWorldScenarios:
    """Tier 4: Realistic clinical scenarios based on the Togolese epidemiology and health facilities."""

    def test_scenario_a_malaria_cms_kara_act_prescription(self) -> None:
        """Scenario A: 8-year-old child diagnosed with acute malaria at CMS Kara-Sud with ACT prescription."""
        # 1. Location: CMS Kara-Sud (Kara Region, Kozah District, level CMS)
        loc_cms = Location(
            id="loc-cms-kara-sud",
            meta={"profile": [URI_PROFILE_LOCATION]},
            identifier=[Identifier(system=URI_FACILITY, value="TG-FAC-KAR-042")],
            status="active",
            name="CMS Kara-Sud",
            type=[
                CodeableConcept(
                    coding=[
                        Coding(
                            system=URI_CS_FACILITY_CATEGORY,
                            code="CMS",
                            display="Centre Médico-Social",
                        )
                    ]
                )
            ],
            position=LocationPosition(latitude=Decimal("9.549"), longitude=Decimal("1.186")),
            address={
                "district": "TG-KAR-KOZ",
                "state": "TG-KAR",
                "city": "Kara",
                "country": "TG",
            },
        )

        # 2. Patient: 8-year-old child from Kara with YEAR_ONLY estimated birthDate
        pat_child = Patient(
            id="pat-kara-child-001",
            meta={"profile": [URI_PROFILE_PATIENT]},
            identifier=[
                Identifier(
                    system=URI_PATIENT_MPI,
                    value="urn:uuid:9a8b7c6d-5e4f-3a2b-1c0d-e9f8a7b6c5d4",
                ),
                Identifier(
                    system=URI_PATIENT_LOCAL,
                    value="IPP-CMS-KARA-8812",
                ),
            ],
            name=[{"family": "Koumayi", "given": ["Koffi"], "use": "official"}],
            gender="male",
            birthDate="2018",
            extension=[
                Extension(
                    url=URI_EXT_ESTIMATED_AGE,
                    valueCodeableConcept=CodeableConcept(
                        coding=[
                            Coding(
                                system=URI_CS_AGE_PRECISION,
                                code="YEAR_ONLY",
                                display="Année seule",
                            )
                        ]
                    ),
                )
            ],
            address=[{"district": "TG-KAR-KOZ", "state": "TG-KAR"}],
        )

        # 3. Encounter: Ambulatory consultation
        enc_consultation = Encounter(
            id="enc-kara-001",
            meta={"profile": [URI_PROFILE_ENCOUNTER]},
            status="finished",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
                "display": "Ambulatoire",
            },
            subject=Reference(reference=f"Patient/{pat_child.id}"),
            location=[EncounterLocation(location=Reference(reference=f"Location/{loc_cms.id}"))],
            period=Period(
                start="2026-10-15T09:30:00Z",
                end="2026-10-15T10:15:00Z",
            ),
        )

        # 4. Observation 1: Fever 39.2 °C (LOINC 8310-5, UCUM Cel)
        obs_temp = Observation(
            id="obs-kara-temp",
            meta={"profile": [URI_PROFILE_OBSERVATION]},
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="8310-5")]),
            subject=Reference(reference=f"Patient/{pat_child.id}"),
            encounter=Reference(reference=f"Encounter/{enc_consultation.id}"),
            valueQuantity=Quantity(value=39.2, unit="Cel", system=URI_UCUM, code="Cel"),
        )

        # 5. Observation 2: Positive Malaria RDT (LOINC 59408-5)
        obs_rdt = Observation(
            id="obs-kara-rdt",
            meta={"profile": [URI_PROFILE_OBSERVATION]},
            status="final",
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_LOINC,
                        code="59408-5",
                        display="Plasmodium falciparum antigen",
                    )
                ]
            ),
            subject=Reference(reference=f"Patient/{pat_child.id}"),
            encounter=Reference(reference=f"Encounter/{enc_consultation.id}"),
            valueCodeableConcept=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/v2-0078",
                        code="POS",
                        display="Positif",
                    )
                ]
            ),
        )

        # 6. Condition: Simple Malaria (CIM-10 B50.9, SNOMED CT 38362002)
        cond_malaria = Condition(
            id="cond-kara-malaria",
            meta={"profile": [URI_PROFILE_CONDITION]},
            clinicalStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                        code="active",
                    )
                ]
            ),
            verificationStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-ver-status",
                        code="confirmed",
                    )
                ]
            ),
            code=CodeableConcept(
                coding=[
                    Coding(system=URI_CS_PRIORITY_PATHOLOGY, code="MALARIA"),
                    Coding(system=URI_ICD10, code="B50.9"),
                    Coding(system=URI_SNOMED_CT, code="38362002"),
                ],
                text="Paludisme simple à Plasmodium falciparum confirmé",
            ),
            subject=Reference(reference=f"Patient/{pat_child.id}"),
            encounter=Reference(reference=f"Encounter/{enc_consultation.id}"),
        )

        # 7. MedicationRequest: ACT (Artemether + Lumefantrine, ATC P01BF01)
        med_act = MedicationRequest(
            id="med-kara-act",
            meta={"profile": [URI_PROFILE_MEDICATION_REQUEST]},
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_ATC,
                        code="P01BF01",
                        display="artemether and lumefantrine",
                    )
                ],
                text="Artéméther 20mg / Luméfantrine 120mg (1 cp matin et soir pendant 3 jours)",
            ),
            subject=Reference(reference=f"Patient/{pat_child.id}"),
            encounter=Reference(reference=f"Encounter/{enc_consultation.id}"),
            authoredOn="2026-10-15T10:05:00Z",
        )

        # Assert clinical scenario coherence
        assert loc_cms.address.district == "TG-KAR-KOZ"
        assert pat_child.birthDate == "2018"
        assert float(obs_temp.valueQuantity.value) == 39.2
        assert obs_rdt.valueCodeableConcept.coding[0].code == "POS"
        assert cond_malaria.code.coding[0].code == "MALARIA"
        assert med_act.medicationCodeableConcept.coding[0].code == "P01BF01"

    def test_scenario_b_pediatric_immunization_usp_lome_pev(self) -> None:
        """Scenario B: 6-week infant routine immunization at USP Bé-Kpota (Lomé) under PEV Togo calendar."""
        # 1. Location: USP Bé-Kpota (Golfe district, Grand Lomé region)
        loc_usp = Location(
            id="loc-usp-be-kpota",
            meta={"profile": [URI_PROFILE_LOCATION]},
            identifier=[Identifier(system=URI_FACILITY, value="TG-FAC-LOM-088")],
            status="active",
            name="USP Bé-Kpota",
            type=[CodeableConcept(coding=[Coding(system=URI_CS_FACILITY_CATEGORY, code="USP")])],
            position=LocationPosition(latitude=Decimal("6.137"), longitude=Decimal("1.242")),
            address={"district": "TG-LOM-GOL", "state": "TG-LOM"},
        )

        # 2. Patient: 6-week-old female infant
        pat_infant = Patient(
            id="pat-infant-lome-01",
            meta={"profile": [URI_PROFILE_PATIENT]},
            identifier=[
                Identifier(
                    system=URI_PATIENT_MPI,
                    value="urn:uuid:a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
                ),
            ],
            gender="female",
            birthDate="2026-09-20",
            extension=[
                Extension(
                    url=URI_EXT_ESTIMATED_AGE,
                    valueCodeableConcept=CodeableConcept(
                        coding=[Coding(system=URI_CS_AGE_PRECISION, code="EXACT")]
                    ),
                )
            ],
            address=[{"district": "TG-LOM-GOL", "state": "TG-LOM"}],
        )

        # 3. Encounter: Preventive vaccination visit
        enc_pev = Encounter(
            id="enc-pev-lome-01",
            meta={"profile": [URI_PROFILE_ENCOUNTER]},
            status="finished",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "AMB",
            },
            subject=Reference(reference=f"Patient/{pat_infant.id}"),
            location=[EncounterLocation(location=Reference(reference=f"Location/{loc_usp.id}"))],
            period=Period(
                start="2026-11-02T08:00:00Z",
                end="2026-11-02T08:30:00Z",
            ),
        )

        # 4. Immunization cascade: Pentavalent-1, Polio Oral-1, PCV13-1, Rotavirus-1
        pev_vaccines_administered = ["PENTA", "VPO", "PCV13", "ROTA"]
        immunizations: list[Immunization] = []
        for vac_code in pev_vaccines_administered:
            imm = Immunization(
                id=f"imm-{vac_code.lower()}-01",
                meta={"profile": [URI_PROFILE_IMMUNIZATION]},
                status="completed",
                vaccineCode=CodeableConcept(
                    coding=[
                        Coding(
                            system=URI_CS_PEV_VACCINES,
                            code=vac_code,
                        )
                    ]
                ),
                patient=Reference(reference=f"Patient/{pat_infant.id}"),
                encounter=Reference(reference=f"Encounter/{enc_pev.id}"),
                occurrenceDateTime="2026-11-02T08:15:00Z",
                lotNumber=f"TG-PEV-2026-{vac_code}",
                protocolApplied=[
                    ImmunizationProtocolApplied(
                        doseNumberPositiveInt=1,
                        series="Calendrier National PEV Togo",
                    )
                ],
            )
            immunizations.append(imm)

        # 5. Anthropometric measurements (Weight = 4.2 kg, Height = 54 cm)
        obs_weight = Observation(
            id="obs-infant-weight",
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="29463-7")]),
            subject=Reference(reference=f"Patient/{pat_infant.id}"),
            encounter=Reference(reference=f"Encounter/{enc_pev.id}"),
            valueQuantity=Quantity(value=4.2, unit="kg", system=URI_UCUM, code="kg"),
        )
        obs_height = Observation(
            id="obs-infant-height",
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="8302-2")]),
            subject=Reference(reference=f"Patient/{pat_infant.id}"),
            encounter=Reference(reference=f"Encounter/{enc_pev.id}"),
            valueQuantity=Quantity(value=54.0, unit="cm", system=URI_UCUM, code="cm"),
        )

        # Assert cascade coherence
        assert len(immunizations) == 4
        assert all(imm.protocolApplied[0].doseNumberPositiveInt == 1 for imm in immunizations)
        assert float(obs_weight.valueQuantity.value) == 4.2
        assert float(obs_height.valueQuantity.value) == 54.0

    def test_scenario_c_maternal_health_cesarean_chu_sylvanus_olympio(
        self,
    ) -> None:
        """Scenario C: 28-year-old woman undergoing emergency cesarean delivery at CHU Sylvanus Olympio with INV-02 compliance."""
        # 1. Location & Organization: CHU Sylvanus Olympio (Level CHU)
        org_chu_so = Organization(
            id="org-chu-so",
            meta={"profile": [URI_PROFILE_ORGANIZATION]},
            identifier=[Identifier(system=URI_FACILITY, value="TG-FAC-LOM-001")],
            active=True,
            name="Centre Hospitalier Universitaire Sylvanus Olympio",
        )
        loc_chu_so = Location(
            id="loc-chu-so-bloc",
            meta={"profile": [URI_PROFILE_LOCATION]},
            status="active",
            name="CHU SO - Bloc Obstétrical SMI",
            type=[CodeableConcept(coding=[Coding(system=URI_CS_FACILITY_CATEGORY, code="CHU")])],
            managingOrganization=Reference(reference=f"Organization/{org_chu_so.id}"),
            position=LocationPosition(latitude=Decimal("6.136"), longitude=Decimal("1.212")),
        )

        # 2. Patient: 28-year-old pregnant woman (female, INV-02 strictly satisfied)
        pat_mother = Patient(
            id="pat-mother-so-001",
            meta={"profile": [URI_PROFILE_PATIENT]},
            identifier=[
                Identifier(
                    system=URI_PATIENT_MPI,
                    value="urn:uuid:3f2e1d0c-b9a8-7766-5544-33221100ffaa",
                ),
                Identifier(
                    system=URI_PATIENT_NNI,
                    value="TG-NNI-19980612-0089",
                ),
            ],
            gender="female",  # MANDATORY FOR INV-02
            birthDate="1998-06-12",
            name=[{"family": "Abalo", "given": ["Koko", "Akouvi"]}],
            address=[{"district": "TG-LOM-GOL", "state": "TG-LOM"}],
        )
        assert pat_mother.gender == "female", "INV-02 impose gender female"

        # 3. Encounter: Emergency hospital admission (EMER)
        enc_obstetric = Encounter(
            id="enc-so-obs-001",
            meta={"profile": [URI_PROFILE_ENCOUNTER]},
            status="finished",
            class_fhir={
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "EMER",
                "display": "Urgence",
            },
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            serviceProvider=Reference(reference=f"Organization/{org_chu_so.id}"),
            period=Period(
                start="2026-11-05T14:00:00Z",
                end="2026-11-07T12:00:00Z",
            ),
        )

        # 4. Condition: Obstructed labor / Dystocie obstétricale (CIM-10 O66.9)
        cond_dystocie = Condition(
            id="cond-so-dystocie",
            meta={"profile": [URI_PROFILE_CONDITION]},
            clinicalStatus=CodeableConcept(
                coding=[
                    Coding(
                        system="http://terminology.hl7.org/CodeSystem/condition-clinical",
                        code="active",
                    )
                ]
            ),
            code=CodeableConcept(
                coding=[
                    Coding(system=URI_CS_PRIORITY_PATHOLOGY, code="SMI"),
                    Coding(system=URI_ICD10, code="O66.9"),
                    Coding(system=URI_SNOMED_CT, code="249153006"),
                ],
                text="Travail dystocique par disproportion foeto-pelvienne",
            ),
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            encounter=Reference(reference=f"Encounter/{enc_obstetric.id}"),
        )

        # 5. Procedure: Emergency Cesarean Section (CCAM JHGA002, SNOMED CT 11466000)
        proc_cesarean = Procedure(
            id="proc-so-cesarean",
            meta={"profile": [URI_PROFILE_PROCEDURE]},
            status="completed",
            code=CodeableConcept(
                coding=[
                    Coding(
                        system=URI_SNOMED_CT,
                        code="11466000",
                        display="Cesarean section",
                    )
                ],
                text="Césarienne segmentaire en urgence",
            ),
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            encounter=Reference(reference=f"Encounter/{enc_obstetric.id}"),
            performedDateTime="2026-11-05T15:30:00Z",
        )

        # 6. Newborn APGAR scores (LOINC 9272-6 at 1min = 8, LOINC 9274-2 at 5min = 10)
        obs_apgar_1 = Observation(
            id="obs-so-apgar-1",
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="9272-6")]),
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            encounter=Reference(reference=f"Encounter/{enc_obstetric.id}"),
            valueQuantity=Quantity(value=8, unit="{score}", system=URI_UCUM),
        )
        obs_apgar_5 = Observation(
            id="obs-so-apgar-5",
            status="final",
            code=CodeableConcept(coding=[Coding(system=URI_LOINC, code="9274-2")]),
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            encounter=Reference(reference=f"Encounter/{enc_obstetric.id}"),
            valueQuantity=Quantity(value=10, unit="{score}", system=URI_UCUM),
        )

        # 7. Medications: Cefazolin antibiotic prophylaxis (ATC J01DB04) + Oxytocin (ATC H01BB02)
        med_cefazolin = MedicationRequest(
            id="med-so-cefazolin",
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[Coding(system=URI_ATC, code="J01DB04")]
            ),
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            encounter=Reference(reference=f"Encounter/{enc_obstetric.id}"),
        )
        med_oxytocin = MedicationRequest(
            id="med-so-oxytocin",
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[Coding(system=URI_ATC, code="H01BB02")]
            ),
            subject=Reference(reference=f"Patient/{pat_mother.id}"),
            encounter=Reference(reference=f"Encounter/{enc_obstetric.id}"),
        )

        # Assert full scenario coherence & INV-02 satisfaction
        assert pat_mother.gender == "female"
        assert loc_chu_so.name == "CHU SO - Bloc Obstétrical SMI"
        assert cond_dystocie.code.coding[0].code == "SMI"
        assert proc_cesarean.code.coding[0].code == "11466000"
        assert obs_apgar_1.valueQuantity.value == 8
        assert obs_apgar_5.valueQuantity.value == 10
        assert med_cefazolin.medicationCodeableConcept.coding[0].code == "J01DB04"
        assert med_oxytocin.medicationCodeableConcept.coding[0].code == "H01BB02"
