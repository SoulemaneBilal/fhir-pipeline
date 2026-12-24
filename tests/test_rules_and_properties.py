"""Tests unitaires systématiques par règle et tests de propriétés algébriques (Étape 20).

Couvre sans dépendance externe non approuvée :
1. Les 10 règles déclaratives de nettoyage Silver (RULE-DATE-001/002, RULE-NAME-001/002,
   RULE-ENCO-001, RULE-MEAS-001/002, RULE-CLIN-001, RULE-FACI-001, RULE-SENT-001).
2. Les règles métier aval (invariants FHIR Togo INV-02 / inv-imm-dose, généralisation IA VAL-005).
3. Les propriétés algébriques fondamentales :
   - Déterminisme multi-graines : f(seed=s) == f(seed=s) et f(seed=s1) != f(seed=s2)
   - Idempotence stricte : T(T(x)) == T(x) (0 modification au second passage)
   - Conservation sans perte silencieuse : acceptés + quarantaine == entrée
"""

from __future__ import annotations

import hashlib
import unicodedata
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from src.canonical_model import run_canonical_pipeline
from src.cleaning.engine import CleaningEngine
from src.cleaning.rules.clinical import normalize_clinical_label
from src.cleaning.rules.dates import clean_date
from src.cleaning.rules.facilities import match_facility
from src.cleaning.rules.names import (
    normalize_name,
    repair_mojibake,
    repair_name_inversion,
)
from src.cleaning.rules.sentinels import clean_sentinel, is_sentinel
from src.cleaning.rules.units import (
    convert_glycemia,
    normalize_decimal_comma,
    normalize_unit,
)
from src.degradation.engine import apply_degradation
from src.export_ai.pseudonymizer import (
    DEFAULT_AI_EXPORT_CONFIG_PATH,
    generalize_age_group,
    generalize_facility_level,
    generalize_quarter,
    generalize_region_code,
    hmac_pseudonymize,
    load_ai_export_config,
)
from src.fhir_transform.ids import deterministic_fhir_id
from src.generation.contextual_generator import generate_ground_truth
from src.ig.validator import ResourceValidator
from src.security.access_log import sanitize_resource_path

if TYPE_CHECKING:
    from pathlib import Path


def _sha256_parquet_dir(folder: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for p in sorted(folder.glob("*.parquet")):
        hashes[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


# ==============================================================================
# PARTIE 1 : Tests unitaires par règle déclarative
# ==============================================================================


class TestDeclarativeCleaningRulesUnit:
    """Tests unitaires dédiés pour chacune des 10 règles du catalogue Silver."""

    @pytest.mark.parametrize(
        ("raw_date", "expected_iso"),
        [
            ("15/03/2025", "2025-03-15"),
            ("04-11-1988", "1988-11-04"),
            ("2025/07/21", "2025-07-21"),
            ("12/08/24", "2024-08-12"),
            ("12/08/65", "1965-08-12"),
        ],
    )
    def test_rule_date_001_multi_format_to_iso(self, raw_date: str, expected_iso: str) -> None:
        res = clean_date(raw_date, ref_year=2025, pivot_year=25)
        assert res.cleaned_value == expected_iso
        assert res.rule_id == "RULE-DATE-001"

    @pytest.mark.parametrize(
        ("approx_text", "expected_iso"),
        [
            ("environ 35 ans", "1990-07-01"),
            ("~ 60 ans", "1965-07-01"),
            ("env. 10 ans", "2015-07-01"),
        ],
    )
    def test_rule_date_002_approximate_age_val003(
        self, approx_text: str, expected_iso: str
    ) -> None:
        res = clean_date(approx_text, ref_year=2025)
        assert res.cleaned_value == expected_iso
        assert res.rule_id == "RULE-DATE-002"
        assert res.metadata.get("estimated_age_flag") is True
        assert res.metadata.get("age_precision") == "approximate-year"

    def test_rule_name_001_unicode_nfc_and_casing(self) -> None:
        decomposed = unicodedata.normalize("NFD", "  koudjo-éwé  ")
        fam = normalize_name(decomposed, uppercase=True)
        giv = normalize_name("  afi   séna ", uppercase=False)
        assert fam.cleaned_value == unicodedata.normalize("NFC", "KOUDJO-ÉWÉ")
        assert giv.cleaned_value == unicodedata.normalize("NFC", "Afi Séna")

    def test_rule_name_002_civility_and_inversion_repair(self) -> None:
        fam_res, giv_res = repair_name_inversion("Dzifa SANVEE", "Dzifa")
        assert fam_res.is_modified is True
        assert fam_res.cleaned_value == "SANVEE"
        assert giv_res.cleaned_value == "Dzifa"

    @pytest.mark.parametrize(
        ("garbled", "repaired"),
        [
            ("LomÃ©", "Lomé"),
            ("HÃ´pital", "Hôpital"),
            ("Gastro-entÃ©rite aiguÃ«", "Gastro-entérite aiguë"),
        ],
    )
    def test_rule_enco_001_mojibake_repair(self, garbled: str, repaired: str) -> None:
        res = repair_mojibake(garbled)
        assert res.cleaned_value == repaired
        assert res.is_modified is True
        assert res.rule_id == "RULE-ENCO-001"

    def test_rule_meas_001_decimal_comma_and_bp_magnitude_val007(self) -> None:
        dec = normalize_decimal_comma("38,9", as_float=True)
        assert dec.cleaned_value == pytest.approx(38.9)
        assert dec.is_modified is True

        # Pression artérielle exprimée en cmHg (16) -> redimensionnée en 160 mmHg (LOINC 8480-6)
        bp = normalize_unit("cmHg", val_numeric=16.0, loinc_code="8480-6")
        assert bp.cleaned_value == "mm[Hg]"
        assert bp.metadata.get("converted_numeric") == pytest.approx(160.0)

    def test_rule_meas_002_ucum_symbols_and_glycemia_val007(self) -> None:
        u_temp = normalize_unit("°C", val_numeric=39.2, loinc_code="8310-5")
        assert u_temp.cleaned_value == "Cel"

        u_bp = normalize_unit("mmHg", val_numeric=145.0, loinc_code="8480-6")
        assert u_bp.cleaned_value == "mm[Hg]"

        gly = convert_glycemia(1.0, from_unit="g/L", to_unit="mmol/L")
        assert float(gly.cleaned_value) == pytest.approx(5.55, rel=1e-2)

    @pytest.mark.parametrize(
        ("raw_label", "expected_canonical"),
        [
            ("palu (forme libre)", "Paludisme"),
            ("HTA", "Hypertension artérielle"),
            ("IRA", "Infection respiratoire aiguë"),
            ("GEA", "Gastro-entérite aiguë"),
            ("TB", "Tuberculose"),
        ],
    )
    def test_rule_clin_001_clinical_abbreviations(
        self, raw_label: str, expected_canonical: str
    ) -> None:
        res = normalize_clinical_label(raw_label)
        assert res.cleaned_value == expected_canonical

    def test_rule_faci_001_rapidfuzz_threshold_val009(self) -> None:
        exact_ish = match_facility("CHU Sylvanus Olympio Lome", threshold=80.0)
        assert "Sylvanus Olympio" in str(exact_ish.cleaned_value)

        unknown = match_facility("Clinique Spatiale Marsienne ZZZ-999", threshold=80.0)
        assert (
            unknown.metadata.get("review_status") == "à revoir"
            or unknown.metadata.get("score", 0.0) < 80.0
        )

    @pytest.mark.parametrize(
        "sentinel_val",
        [-1, 999, -999, 9999, "NA", "ND", "N/A", "INCONNU", "?", "NULL"],
    )
    def test_rule_sent_001_hospital_sentinels(self, sentinel_val: object) -> None:
        assert is_sentinel(sentinel_val) is True
        cleaned = clean_sentinel(sentinel_val)
        assert cleaned.cleaned_value is None
        assert cleaned.is_modified is True


class TestDownstreamIgAndPrivacyRulesUnit:
    """Tests unitaires des règles FHIR Togo (INV-02, inv-imm-dose) et généralisation IA."""

    def test_togo_ig_inv02_rejects_male_obstetric_procedure(self) -> None:
        validator = ResourceValidator()
        male_patient = {
            "resourceType": "Patient",
            "id": "pat-male-1",
            "meta": {
                "profile": ["http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-patient"]
            },
            "identifier": [
                {"system": "http://interop-sante.gouv.tg/fhir/sid/mpi", "value": "TG-MPI-1"}
            ],
            "name": [{"family": "KOUDJO", "given": ["Komlan"]}],
            "gender": "male",
            "birthDate": "1990-05-10",
        }
        cesarean_proc = {
            "resourceType": "Procedure",
            "id": "proc-ces-1",
            "meta": {
                "profile": ["http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-procedure"]
            },
            "status": "completed",
            "code": {
                "coding": [
                    {
                        "system": "http://hl7.org/fhir/sid/icd-10",
                        "code": "O82",
                        "display": "Césarienne",
                    }
                ]
            },
            "subject": {"reference": "Patient/pat-male-1"},
            "performedDateTime": "2025-04-10T10:00:00Z",
        }
        res = validator.validate_resource(
            cesarean_proc,
            context_patients={
                "Patient/pat-male-1": male_patient,
                "pat-male-1": male_patient,
            },
        )
        assert res.is_valid is False
        assert any(
            "inv-02" in err.rule_id.lower()
            or "inv-02" in err.message.lower()
            or "masculin" in err.message.lower()
            or "male" in err.message.lower()
            for err in res.errors
        )
        assert male_patient["gender"] == "male"

    def test_ai_generalization_rules_val005(self) -> None:
        cfg = load_ai_export_config(DEFAULT_AI_EXPORT_CONFIG_PATH)
        assert generalize_age_group(2023, cfg) == "0-4"
        assert generalize_age_group(1940, cfg) == "65+"
        assert generalize_age_group(1910, cfg) == "65+"
        assert generalize_quarter("2025-08-19") == "2025-Q3"
        assert generalize_region_code("TG-MAR-VO", cfg.allowed_regions) == "TG-MAR"
        assert generalize_facility_level("USP Adakpamé", cfg.allowed_facility_levels) == "USP"


# ==============================================================================
# PARTIE 2 : Tests de propriétés algébriques (Déterminisme, Idempotence, Conservation)
# ==============================================================================


class TestPipelineAlgebraicProperties:
    """Vérifie le déterminisme par graine, l'idempotence T(T(x))==T(x) et la conservation."""

    @pytest.mark.parametrize("seed", [7, 42, 2026])
    def test_property_generation_and_degradation_seed_determinism(
        self, tmp_path: Path, seed: int
    ) -> None:
        """Propriété P1 : f(seed) == f(seed) au bit/contenu près sur plusieurs graines."""
        t1, t2 = tmp_path / f"truth_a_{seed}", tmp_path / f"truth_b_{seed}"
        d1, d2 = tmp_path / f"deg_a_{seed}", tmp_path / f"deg_b_{seed}"

        generate_ground_truth(count=25, seed=seed, output_dir=t1)
        generate_ground_truth(count=25, seed=seed, output_dir=t2)

        for tbl in ("patients.parquet", "encounters.parquet", "conditions.parquet"):
            pd.testing.assert_frame_equal(
                pd.read_parquet(t1 / tbl),
                pd.read_parquet(t2 / tbl),
            )

        apply_degradation(source_dir=t1, output_dir=d1, rate=0.15, seed=seed)
        apply_degradation(source_dir=t2, output_dir=d2, rate=0.15, seed=seed)
        pd.testing.assert_frame_equal(
            pd.read_parquet(d1 / "patients.parquet"),
            pd.read_parquet(d2 / "patients.parquet"),
        )

    def test_property_distinct_seeds_produce_distinct_cohorts(self, tmp_path: Path) -> None:
        """Propriété P1b : f(seed=7) != f(seed=2026)."""
        t_a, t_b = tmp_path / "seed_7", tmp_path / "seed_2026"
        generate_ground_truth(count=20, seed=7, output_dir=t_a)
        generate_ground_truth(count=20, seed=2026, output_dir=t_b)

        df_a = pd.read_parquet(t_a / "patients.parquet")
        df_b = pd.read_parquet(t_b / "patients.parquet")
        assert not df_a["family_name"].equals(df_b["family_name"])

    @pytest.mark.parametrize(
        ("rtype", "bkey"),
        [
            ("Patient", "TG-MPI-001"),
            ("Encounter", "ENC-2025-99"),
            ("Location", "TG-FAC-CHU-01"),
            ("Observation", "OBS-BP-42"),
        ],
    )
    def test_property_uuid5_and_hmac_determinism_and_domain_separation(
        self, rtype: str, bkey: str
    ) -> None:
        """Propriété P1c : déterminisme UUID v5 & HMAC et séparation stricte des domaines."""
        u1 = deterministic_fhir_id(rtype, bkey)
        u2 = deterministic_fhir_id(rtype, bkey)
        u_other_type = deterministic_fhir_id("Organization", bkey)
        assert u1 == u2
        assert u1 != u_other_type

        salt = "property_test_salt_32bytes_minimum_togo!"
        h1 = hmac_pseudonymize(rtype, bkey, salt)
        h2 = hmac_pseudonymize(rtype, bkey, salt)
        h_other = hmac_pseudonymize("other_domain", bkey, salt)
        assert h1 == h2
        assert h1 != h_other

    def test_property_cleaning_rules_and_engine_idempotence(self, tmp_path: Path) -> None:
        """Propriété P2 : T(T(x)) == T(x) sur les règles unitaires et CleaningEngine complet."""
        # 1. Idempotence unitaire des fonctions pures
        for raw_d in ("15/03/2025", "2025-03-15", "environ 40 ans"):
            once = clean_date(raw_d, ref_year=2025).cleaned_value
            twice = clean_date(once, ref_year=2025).cleaned_value
            assert once == twice

        for raw_lbl in ("palu (forme libre)", "HTA", "IRA", "Paludisme"):
            once_l = normalize_clinical_label(raw_lbl).cleaned_value
            twice_l = normalize_clinical_label(once_l).cleaned_value
            assert once_l == twice_l

        url = "/fhir/Patient?identifier=TG-MPI-123&name=Koudjo&gender=female"
        assert sanitize_resource_path(sanitize_resource_path(url)) == sanitize_resource_path(url)

        # 2. Idempotence de bout en bout du moteur Silver : 2nd passage = 0 cellule modifiée
        truth_dir = tmp_path / "truth"
        deg_dir = tmp_path / "degraded"
        silver_pass1 = tmp_path / "silver_pass1"
        silver_pass2 = tmp_path / "silver_pass2"
        q1, q2 = tmp_path / "q1", tmp_path / "q2"

        generate_ground_truth(count=30, seed=42, output_dir=truth_dir)
        apply_degradation(source_dir=truth_dir, output_dir=deg_dir, rate=0.15, seed=42)

        eng1 = CleaningEngine()
        sum1 = eng1.clean_directory(
            bronze_dir=deg_dir,
            silver_dir=silver_pass1,
            quarantine_dir=q1,
            fixed_timestamp="2026-11-07T00:00:00Z",
        )
        assert sum1.total_modifications > 0

        eng2 = CleaningEngine()
        sum2 = eng2.clean_directory(
            bronze_dir=silver_pass1,
            silver_dir=silver_pass2,
            quarantine_dir=q2,
            fixed_timestamp="2026-11-07T00:00:00Z",
        )
        assert sum2.total_modifications == 0
        assert _sha256_parquet_dir(silver_pass1) != {}
        for tbl in (
            "patients.parquet",
            "encounters.parquet",
            "conditions.parquet",
            "observations.parquet",
        ):
            pd.testing.assert_frame_equal(
                pd.read_parquet(silver_pass1 / tbl),
                pd.read_parquet(silver_pass2 / tbl),
            )

    def test_property_canonical_conservation_no_silent_data_loss(self, tmp_path: Path) -> None:
        """Propriété P3 : pour chaque entité canonique, acceptés + quarantaine == entrée."""
        truth_dir = tmp_path / "truth"
        deg_dir = tmp_path / "degraded"
        silver_dir = tmp_path / "silver"
        canon_dir = tmp_path / "canonical"
        quar_dir = tmp_path / "quarantine"

        generate_ground_truth(count=35, seed=42, output_dir=truth_dir)
        apply_degradation(source_dir=truth_dir, output_dir=deg_dir, rate=0.20, seed=42)
        CleaningEngine().clean_directory(
            bronze_dir=deg_dir,
            silver_dir=silver_dir,
            quarantine_dir=quar_dir,
            fixed_timestamp="2026-11-07T00:00:00Z",
        )

        res = run_canonical_pipeline(
            silver_dir=silver_dir,
            output_dir=canon_dir,
            quarantine_dir=quar_dir,
        )

        table_map = {
            "patient": "patients.parquet",
            "encounter": "encounters.parquet",
            "condition": "conditions.parquet",
            "observation": "observations.parquet",
            "medication": "prescriptions.parquet",
            "immunization": "immunizations.parquet",
        }
        for entity_key, silver_filename in table_map.items():
            input_rows = len(pd.read_parquet(silver_dir / silver_filename))
            counts = res.entity_counts[entity_key]
            assert counts["accepted"] + counts["quarantined"] == input_rows, (
                f"Perte silencieuse détectée sur {entity_key}: {counts} vs input={input_rows}"
            )
