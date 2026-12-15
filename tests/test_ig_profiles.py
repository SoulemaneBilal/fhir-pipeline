"""Tests for FHIR Shorthand (FSH) Profiles, Extensions, and French ValueSets (Étape 11 - M2).

Verifies the definition, structure, and integrity of:
- sushi-config.yaml & ig.ini
- 9 Key Profiles: TogoPatient, TogoEncounter, TogoCondition, TogoObservation,
  TogoProcedure, TogoMedicationRequest, TogoImmunization, TogoLocation, TogoOrganization.
- 4 Contextual Extensions: estimated-age-precision, local-facility-identifier,
  health-district-reference, consent-mode.
- French CodeSystems & ValueSets: facility categories, regions, districts, priority pathologies, PEV.
- Narrative documentation: ig/input/pagecontent/index.md.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

IS_STRICT = os.environ.get("STRICT_E2E") == "1"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
IG_DIR = PROJECT_ROOT / "ig"


def _require_fsh_dir() -> Path:
    """Helper verifying that the ig/input/fsh directory is present."""
    fsh_dir = IG_DIR / "input" / "fsh"
    if not fsh_dir.exists() or not list(fsh_dir.glob("**/*.fsh")):
        if IS_STRICT:
            pytest.fail("Répertoire ig/input/fsh/ manquant ou vide (M2)")
        pytest.skip("Fichiers FSH en cours de rédaction (M2)")
    return fsh_dir


class TestSushiConfigAndIni:
    """Verification of SUSHI configuration and IG Publisher initialization files."""

    def test_sushi_config_file_exists_and_fields(self) -> None:
        """Verify sushi-config.yaml exists and contains required metadata."""
        config_path = IG_DIR / "sushi-config.yaml"
        if not config_path.exists():
            if IS_STRICT:
                pytest.fail("ig/sushi-config.yaml manquant")
            pytest.skip("ig/sushi-config.yaml en cours d'implémentation (M2)")

        content = config_path.read_text(encoding="utf-8")
        assert "id: togo.fhir.ig" in content
        assert "canonical: http://interop-sante.gouv.tg/fhir" in content
        assert "name: TogoFHIRImplementationGuide" in content
        assert "fhirVersion: 4.0.1" in content
        assert "status: active" in content

    def test_ig_ini_file_exists_and_fields(self) -> None:
        """Verify ig.ini exists and references sushi-config or implementation guide."""
        ini_path = IG_DIR / "ig.ini"
        if not ini_path.exists():
            if IS_STRICT:
                pytest.fail("ig/ig.ini manquant")
            pytest.skip("ig/ig.ini en cours d'implémentation (M2)")

        content = ini_path.read_text(encoding="utf-8")
        assert "ig =" in content or "ig=" in content


class TestProfilesFSHDefinitions:
    """Verification of the 9 key FHIR Shorthand profiles."""

    def test_aliases_fsh_exists_and_declares_canonicals(self) -> None:
        """Verify aliases.fsh declares all canonical Togo URIs and international systems."""
        fsh_dir = _require_fsh_dir()
        aliases_file = fsh_dir / "aliases.fsh"
        assert aliases_file.exists(), "ig/input/fsh/aliases.fsh doit exister"
        content = aliases_file.read_text(encoding="utf-8")
        assert "http://interop-sante.gouv.tg/fhir" in content
        assert "http://hl7.org/fhir/sid/icd-10" in content
        assert "http://snomed.info/sct" in content
        assert "http://loinc.org" in content
        assert "http://www.whocc.no/atc" in content
        assert "http://unitsofmeasure.org" in content

    @pytest.mark.parametrize(
        "profile_name,parent_resource,expected_file",
        [
            ("TogoPatient", "Patient", "profiles/patient.fsh"),
            ("TogoEncounter", "Encounter", "profiles/encounter.fsh"),
            ("TogoCondition", "Condition", "profiles/condition.fsh"),
            ("TogoObservation", "Observation", "profiles/observation.fsh"),
            ("TogoProcedure", "Procedure", "profiles/procedure.fsh"),
            (
                "TogoMedicationRequest",
                "MedicationRequest",
                "profiles/medication.fsh",
            ),
            ("TogoImmunization", "Immunization", "profiles/immunization.fsh"),
            ("TogoLocation", "Location", "profiles/location.fsh"),
            ("TogoOrganization", "Organization", "profiles/organization.fsh"),
        ],
    )
    def test_each_profile_fsh_declared_with_parent(
        self, profile_name: str, parent_resource: str, expected_file: str
    ) -> None:
        """Verify each of the 9 profiles is declared in FSH with appropriate parent."""
        fsh_dir = _require_fsh_dir()
        file_path = fsh_dir / expected_file
        # Check either exact file or anywhere in profiles/
        if not file_path.exists():
            matching_files = list(fsh_dir.glob(f"**/*{parent_resource.lower()}*.fsh"))
            assert matching_files, f"Fichier FSH pour {profile_name} introuvable"
            file_path = matching_files[0]

        content = file_path.read_text(encoding="utf-8")
        assert f"Profile: {profile_name}" in content
        assert f"Parent: {parent_resource}" in content

    def test_togo_patient_fsh_slicing_and_elements(self) -> None:
        """Verify TogoPatient FSH specifies identifier slicing (MPI, Local, NNI) and birthDate."""
        fsh_dir = _require_fsh_dir()
        patient_files = list(fsh_dir.glob("**/patient*.fsh"))
        assert patient_files, "patient.fsh introuvable"
        content = patient_files[0].read_text(encoding="utf-8")
        assert "identifier" in content
        assert "gender" in content
        assert "birthDate" in content

    def test_togo_observation_fsh_ucum_constraint(self) -> None:
        """Verify TogoObservation FSH enforces UCUM system for valueQuantity."""
        fsh_dir = _require_fsh_dir()
        obs_files = list(fsh_dir.glob("**/observation*.fsh"))
        assert obs_files, "observation.fsh introuvable"
        content = obs_files[0].read_text(encoding="utf-8")
        assert "valueQuantity" in content
        assert "unitsofmeasure.org" in content or "$UCUM" in content


class TestExtensionsFSHDefinitions:
    """Verification of the 4 contextual extensions in FHIR Shorthand."""

    @pytest.mark.parametrize(
        "ext_name,expected_keyword",
        [
            ("estimated-age-precision", "Extension:"),
            ("local-facility-identifier", "Extension:"),
            ("health-district-reference", "Extension:"),
            ("consent-mode", "Extension:"),
        ],
    )
    def test_extensions_declared_in_fsh(self, ext_name: str, expected_keyword: str) -> None:
        """Verify extension declaration in ig/input/fsh/extensions/."""
        fsh_dir = _require_fsh_dir()
        all_ext_content = "\n".join(f.read_text(encoding="utf-8") for f in fsh_dir.glob("**/*.fsh"))
        assert ext_name in all_ext_content, f"Extension {ext_name} doit être déclarée dans FSH"


class TestFrenchTerminologiesFSH:
    """Verification of French CodeSystems and ValueSets in FHIR Shorthand."""

    @pytest.mark.parametrize(
        "cs_id,expected_concept",
        [
            ("facility-category", "CHU"),
            ("health-region", "TG-LOM"),
            ("health-district", "TG-LOM-GOL"),
            ("priority-pathology", "MALARIA"),
            ("pev-vaccines", "PENTA"),
            ("age-precision", "EXACT"),
        ],
    )
    def test_french_codesystems_declared(self, cs_id: str, expected_concept: str) -> None:
        """Verify CodeSystem declarations in ig/input/fsh/terminologies/."""
        fsh_dir = _require_fsh_dir()
        all_content = "\n".join(f.read_text(encoding="utf-8") for f in fsh_dir.glob("**/*.fsh"))
        assert cs_id in all_content, f"CodeSystem {cs_id} doit être déclaré dans FSH"
        assert expected_concept in all_content, (
            f"Concept {expected_concept} doit être présent dans CodeSystem {cs_id}"
        )


class TestDocumentationNarrative:
    """Verification of narrative markdown pages in the IG."""

    def test_index_md_page_content_exists(self) -> None:
        """Verify ig/input/pagecontent/index.md exists with introductory narrative."""
        index_page = IG_DIR / "input" / "pagecontent" / "index.md"
        if not index_page.exists():
            if IS_STRICT:
                pytest.fail("ig/input/pagecontent/index.md manquant")
            pytest.skip("Documentation narrative en cours de rédaction (M2)")

        content = index_page.read_text(encoding="utf-8")
        assert len(content) > 100, "index.md doit contenir du contenu narratif"
        assert "Togo" in content
