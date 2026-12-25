"""Adversarial stress-testing suite for Milestone 2 (Record Linkage, Classifier, MPI & Storage).

Empirical challenger harness designed to aggressively probe:
1. Permutation invariance of deterministic MPI ID derivation across shuffles.
2. Strict zero-fusion enforcement between incompatible biological sexes.
3. Idempotence and edge-case handling of manual review logging in A_VALIDER.md.
4. Evaluation engine behavior under extreme and degraded inputs.
"""

from __future__ import annotations

import random
import unicodedata
import uuid
from typing import TYPE_CHECKING

import duckdb
import numpy as np
import pandas as pd
from splink import DuckDBAPI, Linker

from src.matching.classifier import classify_pairs, enforce_zero_sex_fusion
from src.matching.config import (
    NAMESPACE_TOGO_MPI,
)
from src.matching.engine import run_linkage
from src.matching.evaluation import evaluate_linkage_against_ground_truth
from src.matching.mpi import generate_deterministic_mpi_ids
from src.matching.settings import create_togo_mpi_settings
from src.matching.storage import (
    LINKAGE_TABLE_COLUMNS,
    build_linkage_table,
    record_manual_review_cases,
    save_linkage_table,
)

if TYPE_CHECKING:
    from pathlib import Path

# ==============================================================================
# Challenge 1: Adversarial Determinism & Permutation Invariance
# ==============================================================================


class TestAdversarialDeterminismAndPermutation:
    """Stress tests asserting 100% permutation invariance of MPI generation."""

    def test_mpi_id_shuffled_cluster_members_invariance(self) -> None:
        """Asserts that shuffling patient presentation order within a cluster NEVER alters MPI ID."""
        pids = [f"TG-PAT-{i:04d}" for i in range(1, 26)]
        cluster_id = 42

        # Compute baseline
        base_df = pd.DataFrame({"cluster_id": [cluster_id] * len(pids), "patient_id": pids})
        base_map = generate_deterministic_mpi_ids(base_df)
        base_mpi_id = base_map[cluster_id]

        assert base_mpi_id.startswith("TG-MPI-")

        # 50 random permutations
        rng = random.Random(42)
        for i in range(50):
            shuffled_pids = list(pids)
            rng.shuffle(shuffled_pids)
            shuffled_df = pd.DataFrame(
                {"cluster_id": [cluster_id] * len(shuffled_pids), "patient_id": shuffled_pids}
            )
            shuffled_map = generate_deterministic_mpi_ids(shuffled_df)
            assert shuffled_map[cluster_id] == base_mpi_id, (
                f"Permutation {i} produced inconsistent MPI ID: {shuffled_map[cluster_id]} != {base_mpi_id}"
            )

    def test_mpi_id_interleaved_multi_cluster_shuffling(self) -> None:
        """Asserts that interleaving rows from multiple clusters randomly produces identical MPI IDs."""
        rows = []
        for c in range(10):
            for p in range(5):
                rows.append({"cluster_id": f"cluster-{c}", "patient_id": f"pat-{c}-{p:02d}"})

        base_df = pd.DataFrame(rows)
        base_map = generate_deterministic_mpi_ids(base_df)

        rng = random.Random(999)
        for i in range(30):
            shuffled_rows = list(rows)
            rng.shuffle(shuffled_rows)
            shuffled_df = pd.DataFrame(shuffled_rows)
            shuffled_map = generate_deterministic_mpi_ids(shuffled_df)
            assert shuffled_map == base_map, (
                f"Interleaved shuffle {i} produced mismatch with base MPI map."
            )

    def test_mpi_id_extreme_string_lexicographical_order(self) -> None:
        """Asserts deterministic canonical seed selection with tricky string representations."""
        # 'P-10' is lexicographically smaller than 'P-2'
        pids = ["P-2", "P-10", "P-1", "P-02", "P-01"]
        df = pd.DataFrame({"cluster_id": [1] * len(pids), "patient_id": pids})
        mpi_map = generate_deterministic_mpi_ids(df)

        expected_seed = min(pids)  # 'P-01'
        expected_uuid = uuid.uuid5(NAMESPACE_TOGO_MPI, f"mpi:{expected_seed}")
        assert mpi_map[1] == f"TG-MPI-{expected_uuid}"

    def test_mpi_id_singletons_consistency_with_linkage_table(self) -> None:
        """Asserts singletons receive identical deterministic MPI IDs whether mapped or unmapped."""
        pids = ["solo-001", "solo-002", "solo-003"]
        patients_df = pd.DataFrame(
            [
                {
                    "patient_id": pid,
                    "gender": "male",
                    "source_file": "patients.parquet",
                    "source_row": i,
                    "content_hash": "hash",
                }
                for i, pid in enumerate(pids)
            ]
        )

        clusters_df = pd.DataFrame([{"patient_id": pid, "cluster_id": f"c-{pid}"} for pid in pids])
        mpi_map = generate_deterministic_mpi_ids(clusters_df)

        # Build linkage table
        linkage_df = build_linkage_table(
            patients_df, clusters_df, mpi_map, pairwise_predictions=pd.DataFrame()
        )

        for _, row in linkage_df.iterrows():
            pid = row["source_patient_id"]
            expected_uuid = uuid.uuid5(NAMESPACE_TOGO_MPI, f"mpi:{pid}")
            expected_mpi = f"TG-MPI-{expected_uuid}"
            assert row["mpi_id"] == expected_mpi
            assert row["link_tier"] == "distinct_singleton"


# ==============================================================================
# Challenge 2: Adversarial Zero-Sex-Fusion Challenge
# ==============================================================================


class TestAdversarialZeroSexFusion:
    """Stress tests asserting opposite biological sexes NEVER merge under any scenario."""

    def test_adversarial_twin_attack_cross_gender_pairs_purged(self) -> None:
        """Adversarial Twin Attack: Identical names, DOBs, phones, addresses, differing only in sex."""
        # 4 records: 2 pairs of identical twins of opposite sexes
        patients_df = pd.DataFrame(
            [
                {
                    "patient_id": "M1",
                    "gender": "male",
                    "family_name": "Koffi",
                    "given_name": "Afi",
                    "birth_date": "2000-01-01",
                    "phone_number": "+22890000001",
                    "address_region_code": "TG-M",
                },
                {
                    "patient_id": "F1",
                    "gender": "female",
                    "family_name": "Koffi",
                    "given_name": "Afi",
                    "birth_date": "2000-01-01",
                    "phone_number": "+22890000001",
                    "address_region_code": "TG-M",
                },
                {
                    "patient_id": "M2",
                    "gender": "male",
                    "family_name": "Lawson",
                    "given_name": "Messan",
                    "birth_date": "1995-05-12",
                    "phone_number": "+22891234567",
                    "address_region_code": "TG-L",
                },
                {
                    "patient_id": "F2",
                    "gender": "female",
                    "family_name": "Lawson",
                    "given_name": "Messan",
                    "birth_date": "1995-05-12",
                    "phone_number": "+22891234567",
                    "address_region_code": "TG-L",
                },
            ]
        )

        # Hostile pairwise predictions giving 0.9999 match probability to cross-gender pairs
        hostile_predictions = pd.DataFrame(
            [
                {
                    "patient_id_l": "M1",
                    "patient_id_r": "F1",
                    "match_probability": 0.9999,
                    "match_weight": 9.9,
                },
                {
                    "patient_id_l": "M2",
                    "patient_id_r": "F2",
                    "match_probability": 0.9999,
                    "match_weight": 9.9,
                },
                {
                    "patient_id_l": "M1",
                    "patient_id_r": "M2",
                    "match_probability": 0.1000,
                    "match_weight": -2.0,
                },
            ]
        )

        # 1. Enforce zero sex fusion
        sanitized_preds = enforce_zero_sex_fusion(hostile_predictions, patients_df)

        # Cross-gender pairs MUST be eliminated
        assert len(sanitized_preds) == 1
        assert sanitized_preds.iloc[0]["patient_id_l"] == "M1"
        assert sanitized_preds.iloc[0]["patient_id_r"] == "M2"
        assert sanitized_preds.iloc[0]["match_probability"] == 0.1000

        # 2. Derive classification
        classified = classify_pairs(sanitized_preds)
        assert len(classified["auto_matches"]) == 0
        assert len(classified["review_matches"]) == 0
        assert len(classified["distinct_pairs"]) == 1

        # 3. Simulate clusters resulting from sanitized predictions (all singletons)
        clusters_df = pd.DataFrame(
            [
                {"patient_id": pid, "cluster_id": i + 1}
                for i, pid in enumerate(patients_df["patient_id"])
            ]
        )
        mpi_map = generate_deterministic_mpi_ids(clusters_df)

        # 4. Storage linkage table
        linkage_df = build_linkage_table(patients_df, clusters_df, mpi_map, sanitized_preds)

        # 5. ABSOLUTE ASSERTION: No two patients of different sexes share the same mpi_id
        merged_check = linkage_df.merge(
            patients_df[["patient_id", "gender"]],
            left_on="source_patient_id",
            right_on="patient_id",
        )
        for mpi_id, grp in merged_check.groupby("mpi_id"):
            genders = grp["gender"].unique()
            assert len(genders) == 1, (
                f"VIOLATION OF INV-02: Cluster {mpi_id} merged opposite sexes: {genders}"
            )

    def test_enforce_zero_sex_fusion_missing_or_corrupted_genders(self) -> None:
        """Asserts records with null, empty string, or whitespace genders are strictly blocked."""
        patients_df = pd.DataFrame(
            [
                {"patient_id": "P-VALID-M", "gender": "male"},
                {"patient_id": "P-VALID-F", "gender": "female"},
                {"patient_id": "P-NULL-1", "gender": None},
                {"patient_id": "P-NULL-2", "gender": np.nan},
                {"patient_id": "P-EMPTY", "gender": ""},
                {"patient_id": "P-WHITESPACE", "gender": "   "},
            ]
        )

        test_pairs = [
            # valid male with valid female -> blocked
            {"patient_id_l": "P-VALID-M", "patient_id_r": "P-VALID-F", "match_probability": 0.99},
            # valid male with null -> blocked
            {"patient_id_l": "P-VALID-M", "patient_id_r": "P-NULL-1", "match_probability": 0.99},
            # null with null -> blocked (missing biological sex cannot be proven identical)
            {"patient_id_l": "P-NULL-1", "patient_id_r": "P-NULL-2", "match_probability": 0.99},
            # empty with empty -> blocked
            {"patient_id_l": "P-EMPTY", "patient_id_r": "P-WHITESPACE", "match_probability": 0.99},
        ]
        preds_df = pd.DataFrame(test_pairs)
        filtered = enforce_zero_sex_fusion(preds_df, patients_df)

        assert len(filtered) == 0, (
            f"Expected all unverified/cross sex pairs to be blocked, but {len(filtered)} survived."
        )

    def test_case_and_whitespace_insensitivity_for_compatible_sex(self) -> None:
        """Asserts ' MALE ' and 'male' or 'Female' and 'FEMALE' are correctly recognized as compatible."""
        patients_df = pd.DataFrame(
            [
                {"patient_id": "M1", "gender": "  male  "},
                {"patient_id": "M2", "gender": "MALE"},
                {"patient_id": "F1", "gender": "Female"},
                {"patient_id": "F2", "gender": " female\n"},
            ]
        )
        preds_df = pd.DataFrame(
            [
                {"patient_id_l": "M1", "patient_id_r": "M2", "match_probability": 0.98},
                {"patient_id_l": "F1", "patient_id_r": "F2", "match_probability": 0.97},
                {"patient_id_l": "M1", "patient_id_r": "F1", "match_probability": 0.99},
            ]
        )
        filtered = enforce_zero_sex_fusion(preds_df, patients_df)
        assert len(filtered) == 2
        surviving_pairs = set(zip(filtered["patient_id_l"], filtered["patient_id_r"], strict=False))
        assert ("M1", "M2") in surviving_pairs
        assert ("F1", "F2") in surviving_pairs
        assert ("M1", "F1") not in surviving_pairs

    def test_classify_pairs_nan_and_none_probability_routed_to_distinct(self) -> None:
        """Asserts candidate pairs with NaN or None probabilities are classified as distinct."""
        preds_df = pd.DataFrame(
            [
                {"patient_id_l": "P1", "patient_id_r": "P2", "match_probability": 0.98},
                {"patient_id_l": "P3", "patient_id_r": "P4", "match_probability": 0.85},
                {"patient_id_l": "P5", "patient_id_r": "P6", "match_probability": 0.20},
                {"patient_id_l": "P7", "patient_id_r": "P8", "match_probability": np.nan},
                {"patient_id_l": "P9", "patient_id_r": "P10", "match_probability": None},
            ]
        )
        classified = classify_pairs(preds_df)

        assert len(classified["auto_matches"]) == 1
        assert len(classified["review_matches"]) == 1
        assert len(classified["distinct_pairs"]) == 3

        distinct_pids = set(classified["distinct_pairs"]["patient_id_l"])
        assert "P5" in distinct_pids
        assert "P7" in distinct_pids
        assert "P9" in distinct_pids

        # Ensure partition completeness (no rows silently lost)
        total_classified = (
            len(classified["auto_matches"])
            + len(classified["review_matches"])
            + len(classified["distinct_pairs"])
        )
        assert total_classified == len(preds_df)


# ==============================================================================
# Challenge 3: Manual Review Idempotence & Cross-Pair Vulnerabilities
# ==============================================================================


class TestAdversarialManualReviewIdempotence:
    """Stress tests asserting strict idempotence and investigating potential cross-pair collision bugs."""

    def test_manual_review_exact_idempotence(self, tmp_path: Path) -> None:
        """Asserts repeated execution with identical review pairs produces ZERO file duplicates."""
        review_file = tmp_path / "A_VALIDER.md"
        review_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": "REV-001",
                    "patient_id_r": "REV-002",
                    "match_probability": 0.82,
                    "match_weight": 3.4,
                },
                {
                    "patient_id_l": "REV-003",
                    "patient_id_r": "REV-004",
                    "match_probability": 0.76,
                    "match_weight": 2.1,
                },
            ]
        )
        patients_df = pd.DataFrame(
            [
                {
                    "patient_id": "REV-001",
                    "family_name": "Mensah",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1990-01-01",
                },
                {
                    "patient_id": "REV-002",
                    "family_name": "Mensah",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1990-01-02",
                },
                {
                    "patient_id": "REV-003",
                    "family_name": "Ayité",
                    "given_name": "Ama",
                    "gender": "female",
                    "birth_date": "1985-06-15",
                },
                {
                    "patient_id": "REV-004",
                    "family_name": "Ayite",
                    "given_name": "Ama",
                    "gender": "female",
                    "birth_date": "1985-06-15",
                },
            ]
        )

        # Call 1: Should append 2 cases
        added_1 = record_manual_review_cases(
            review_pairs, patients_df, output_path=str(review_file)
        )
        assert added_1 == 2
        content_1 = review_file.read_text(encoding="utf-8")
        line_count_1 = len(content_1.strip().splitlines())

        # Call 2: Should append 0 cases
        added_2 = record_manual_review_cases(
            review_pairs, patients_df, output_path=str(review_file)
        )
        assert added_2 == 0
        content_2 = review_file.read_text(encoding="utf-8")
        line_count_2 = len(content_2.strip().splitlines())

        assert content_1 == content_2
        assert line_count_1 == line_count_2

    def test_manual_review_substring_and_cross_pair_collision_probe(self, tmp_path: Path) -> None:
        """Adversarial probe: tests whether ID substring matching or cross-pair ID sharing causes false drops.

        Scenario:
        Run 1: logs pair (P1, P2) and pair (P3, P4).
        Run 2: attempts to log a NEW pair (P2, P3).
        If the idempotence check naively checks 'pid_l in content and pid_r in content',
        pair (P2, P3) will be erroneously dropped because 'P2' and 'P3' exist in content!
        """
        review_file = tmp_path / "A_VALIDER_COLLISION.md"
        patients_df = pd.DataFrame(
            [
                {"patient_id": f"PAT-{i}", "family_name": f"Nom{i}", "given_name": f"Pre{i}"}
                for i in range(1, 10)
            ]
        )

        run1_pairs = pd.DataFrame(
            [
                {"patient_id_l": "PAT-1", "patient_id_r": "PAT-2", "match_probability": 0.85},
                {"patient_id_l": "PAT-3", "patient_id_r": "PAT-4", "match_probability": 0.80},
            ]
        )

        # Log Run 1
        n1 = record_manual_review_cases(run1_pairs, patients_df, output_path=str(review_file))
        assert n1 == 2

        # Run 2: NEW distinct pair between PAT-2 and PAT-3
        run2_pairs = pd.DataFrame(
            [
                {"patient_id_l": "PAT-2", "patient_id_r": "PAT-3", "match_probability": 0.78},
            ]
        )

        n2 = record_manual_review_cases(run2_pairs, patients_df, output_path=str(review_file))

        # Expected behavior: A new distinct pair (PAT-2, PAT-3) MUST be recorded (n2 == 1)
        # Bug: Global 'pid_l in existing_content and pid_r in existing_content' drops it.
        assert n2 == 1, (
            f"Vulnerability 2: Pair (PAT-2, PAT-3) was dropped (n2={n2}) because both individual IDs "
            f"appear in prior unrelated pairs in existing_content."
        )


# ==============================================================================
# Challenge 4: Evaluation Metrics Robustness
# ==============================================================================


class TestAdversarialEvaluationMetrics:
    """Stress tests on evaluation metrics calculation under edge cases."""

    def test_evaluation_against_synthetic_perfect_and_worst_cases(self, tmp_path: Path) -> None:
        """Tests metrics on empty, zero-match, and perfect-match predictions."""
        # Create a mock alterations log
        mock_alt = tmp_path / "mock_alterations.parquet"
        alt_data = pd.DataFrame(
            [
                {
                    "rule_id": "RULE-DUPL-001",
                    "table_name": "patients",
                    "original_value": "A",
                    "row_id": "A_dup",
                },
                {
                    "rule_id": "RULE-DUPL-001",
                    "table_name": "patients",
                    "original_value": "B",
                    "row_id": "B_dup",
                },
            ]
        )
        alt_data.to_parquet(mock_alt, index=False)

        # 1. Perfect match
        perfect_preds = pd.DataFrame(
            [
                {"patient_id_l": "A", "patient_id_r": "A_dup", "match_probability": 0.99},
                {"patient_id_l": "B", "patient_id_r": "B_dup", "match_probability": 0.98},
            ]
        )
        metrics_perf = evaluate_linkage_against_ground_truth(
            perfect_preds, alterations_log_path=str(mock_alt)
        )
        assert metrics_perf.tp == 2
        assert metrics_perf.fp == 0
        assert metrics_perf.fn == 0
        assert metrics_perf.precision == 1.0
        assert metrics_perf.recall == 1.0
        assert metrics_perf.f1_score == 1.0

        # 2. Total mismatch (100% false positives)
        fp_preds = pd.DataFrame(
            [
                {"patient_id_l": "X", "patient_id_r": "Y", "match_probability": 0.99},
            ]
        )
        metrics_fp = evaluate_linkage_against_ground_truth(
            fp_preds, alterations_log_path=str(mock_alt)
        )
        assert metrics_fp.tp == 0
        assert metrics_fp.fp == 1
        assert metrics_fp.fn == 2
        assert metrics_fp.precision == 0.0
        assert metrics_fp.recall == 0.0
        assert metrics_fp.f1_score == 0.0

        # 3. Missing alterations file
        metrics_missing = evaluate_linkage_against_ground_truth(
            perfect_preds, alterations_log_path=str(tmp_path / "non_existent.parquet")
        )
        assert metrics_missing.tp == 0
        assert metrics_missing.ground_truth_duplicates == 0


# ==============================================================================
# Challenge 5: Adversarial Demographic Robustness (Unicode, Whitespace & Corrupted)
# ==============================================================================


class TestAdversarialDemographicRobustness:
    """Stress tests on complex demographics, Unicode normalization, whitespace, and corruption."""

    def test_unicode_normalization_nfc_vs_nfd_equivalence(self) -> None:
        """Asserts NFC and NFD representations of Togolese names match correctly within a realistic cohort."""
        name_nfc = unicodedata.normalize("NFC", "Ayité")
        name_nfd = unicodedata.normalize("NFD", "Ayité")
        assert name_nfc != name_nfd, "NFC and NFD byte representations must differ"

        records = [
            {
                "patient_id": "P-NFC",
                "gender": "male",
                "family_name": name_nfc,
                "given_name": "Koffi",
                "birth_date": "1990-05-15",
                "address_region_code": "TG-M",
                "phone_number": "+22890123456",
            },
            {
                "patient_id": "P-NFD",
                "gender": "male",
                "family_name": name_nfd,
                "given_name": "Koffi",
                "birth_date": "1990-05-15",
                "address_region_code": "TG-M",
                "phone_number": "+22890123456",
            },
        ]
        # Distractor background cohort to allow standard Fellegi-Sunter u-probability calibration
        for i in range(1, 11):
            records.append(
                {
                    "patient_id": f"BG-U-{i}",
                    "gender": "female" if i % 2 == 0 else "male",
                    "family_name": f"Distractor{i}",
                    "given_name": f"Given{i}",
                    "birth_date": f"198{i % 9}-0{i % 9 + 1}-10",
                    "address_region_code": f"TG-{i}",
                    "phone_number": f"+2289999000{i}",
                }
            )

        patients_df = pd.DataFrame(records)

        preds, clusters = run_linkage(patients_df, threshold_match=0.90, threshold_review=0.70)
        nfc_nfd_pairs = preds[
            ((preds["patient_id_l"] == "P-NFC") & (preds["patient_id_r"] == "P-NFD"))
            | ((preds["patient_id_l"] == "P-NFD") & (preds["patient_id_r"] == "P-NFC"))
        ]
        assert len(nfc_nfd_pairs) == 1
        assert nfc_nfd_pairs.iloc[0]["match_probability"] >= 0.90

        # Both must share the same cluster
        nfc_cluster = clusters.loc[clusters["patient_id"] == "P-NFC", "cluster_id"].iloc[0]
        nfd_cluster = clusters.loc[clusters["patient_id"] == "P-NFD", "cluster_id"].iloc[0]
        assert nfc_cluster == nfd_cluster

    def test_names_with_accents_hyphens_and_apostrophes(self) -> None:
        """Asserts complex Togolese patronyms (hyphens, apostrophes, spaces) match robustly."""
        records = [
            {
                "patient_id": "P-COMPLEX-1",
                "gender": "female",
                "family_name": "  Koffi-Gueye  ",
                "given_name": "Ablam d'Almeida",
                "birth_date": "1988-11-20",
                "address_region_code": "TG-C",
                "phone_number": "+228 91 23 45 67",
            },
            {
                "patient_id": "P-COMPLEX-2",
                "gender": "female",
                "family_name": "Koffi-Gueye",
                "given_name": "Ablam d'Almeida",
                "birth_date": "1988-11-20",
                "address_region_code": "TG-C",
                "phone_number": "+228 91 23 45 67",
            },
        ]
        for i in range(1, 11):
            records.append(
                {
                    "patient_id": f"BG-C-{i}",
                    "gender": "male" if i % 2 == 0 else "female",
                    "family_name": f"Distractor{i}",
                    "given_name": f"Given{i}",
                    "birth_date": f"197{i % 9}-0{i % 9 + 1}-10",
                    "address_region_code": f"TG-{i}",
                    "phone_number": f"+2289888000{i}",
                }
            )

        patients_df = pd.DataFrame(records)

        preds, clusters = run_linkage(patients_df, threshold_match=0.90, threshold_review=0.70)
        complex_pairs = preds[
            ((preds["patient_id_l"] == "P-COMPLEX-1") & (preds["patient_id_r"] == "P-COMPLEX-2"))
            | ((preds["patient_id_l"] == "P-COMPLEX-2") & (preds["patient_id_r"] == "P-COMPLEX-1"))
        ]
        assert len(complex_pairs) == 1
        assert complex_pairs.iloc[0]["match_probability"] >= 0.90

        c1 = clusters.loc[clusters["patient_id"] == "P-COMPLEX-1", "cluster_id"].iloc[0]
        c2 = clusters.loc[clusters["patient_id"] == "P-COMPLEX-2", "cluster_id"].iloc[0]
        assert c1 == c2

    def test_corrupted_and_missing_non_gender_demographics_fail_safe(self) -> None:
        """Asserts corrupted birth dates ('9999-99-99', malformed) and null fields do not crash engine."""
        patients_df = pd.DataFrame(
            [
                {
                    "patient_id": "P-CORRUPT-1",
                    "gender": "female",
                    "family_name": "Abalo",
                    "given_name": "Akossiwa",
                    "birth_date": "invalid-date-format",
                    "address_region_code": None,
                    "phone_number": "not-a-phone",
                },
                {
                    "patient_id": "P-CORRUPT-2",
                    "gender": "female",
                    "family_name": "Abalo",
                    "given_name": "Akossiwa",
                    "birth_date": "9999-99-99",
                    "address_region_code": "",
                    "phone_number": None,
                },
                {
                    "patient_id": "P-NULL-ALL",
                    "gender": "female",
                    "family_name": None,
                    "given_name": None,
                    "birth_date": None,
                    "address_region_code": None,
                    "phone_number": None,
                },
            ]
        )

        # Must execute cleanly with zero uncaught exceptions and produce singletons
        preds, clusters = run_linkage(patients_df, threshold_match=0.95, threshold_review=0.70)
        assert len(clusters) == 3
        assert clusters["cluster_id"].nunique() == 3


# ==============================================================================
# Challenge 6: Transitive Chains & Star Graph Cluster Resolution
# ==============================================================================


class TestAdversarialTransitiveClustersAndStarGraphs:
    """Stress tests asserting correct connected-component closure on complex graphs."""

    def test_five_record_transitive_chain_clustering(self) -> None:
        """Asserts a 5-record transitive chain (A-B-C-D-E) resolves to a single cluster of size 5."""
        pids = [f"CHAIN-{i}" for i in range(1, 6)]
        patients_df = pd.DataFrame(
            [
                {
                    "patient_id": pid,
                    "gender": "male",
                    "family_name": "Fam",
                    "given_name": f"Node{i}",
                }
                for i, pid in enumerate(pids, 1)
            ]
        )

        # Pairwise predictions forming a linear chain graph
        chain_preds = pd.DataFrame(
            [
                {
                    "patient_id_l": "CHAIN-1",
                    "patient_id_r": "CHAIN-2",
                    "match_probability": 0.98,
                    "match_weight": 8.0,
                    "gender_l": "male",
                    "gender_r": "male",
                },
                {
                    "patient_id_l": "CHAIN-2",
                    "patient_id_r": "CHAIN-3",
                    "match_probability": 0.97,
                    "match_weight": 7.5,
                    "gender_l": "male",
                    "gender_r": "male",
                },
                {
                    "patient_id_l": "CHAIN-3",
                    "patient_id_r": "CHAIN-4",
                    "match_probability": 0.96,
                    "match_weight": 7.0,
                    "gender_l": "male",
                    "gender_r": "male",
                },
                {
                    "patient_id_l": "CHAIN-4",
                    "patient_id_r": "CHAIN-5",
                    "match_probability": 0.95,
                    "match_weight": 6.8,
                    "gender_l": "male",
                    "gender_r": "male",
                },
            ]
        )

        db_api = DuckDBAPI()
        settings = create_togo_mpi_settings()
        linker = Linker(db_api.register(patients_df, table_name="patients"), settings)
        filtered_df = db_api.register(chain_preds, table_name="chain_preds")
        clusters_res = linker.clustering.cluster_pairwise_predictions_at_threshold(
            filtered_df, threshold_match_probability=0.95
        )
        clusters_df = clusters_res.as_pandas_dataframe()

        # All 5 nodes must belong to the exact same cluster
        assert clusters_df["cluster_id"].nunique() == 1
        assert len(clusters_df) == 5

        mpi_map = generate_deterministic_mpi_ids(clusters_df)
        assert len(mpi_map) == 1
        cluster_id = list(mpi_map.keys())[0]
        expected_seed = "CHAIN-1"
        expected_uuid = uuid.uuid5(NAMESPACE_TOGO_MPI, f"mpi:{expected_seed}")
        assert mpi_map[cluster_id] == f"TG-MPI-{expected_uuid}"

        linkage_df = build_linkage_table(patients_df, clusters_df, mpi_map, chain_preds)
        assert len(linkage_df) == 5
        assert (linkage_df["cluster_size"] == 5).all()
        assert (linkage_df["link_tier"] == "automatic_merge").all()
        assert (linkage_df["mpi_id"] == f"TG-MPI-{expected_uuid}").all()

    def test_star_graph_clustering_with_central_hub(self) -> None:
        """Asserts a star graph with central hub X linked to Y1, Y2, Y3, Y4 resolves to cluster size 5."""
        pids = ["HUB-X", "SPOKE-1", "SPOKE-2", "SPOKE-3", "SPOKE-4"]
        patients_df = pd.DataFrame(
            [
                {"patient_id": pid, "gender": "female", "family_name": "HubFam", "given_name": pid}
                for pid in pids
            ]
        )

        star_preds = pd.DataFrame(
            [
                {
                    "patient_id_l": "HUB-X",
                    "patient_id_r": f"SPOKE-{i}",
                    "match_probability": 0.99,
                    "match_weight": 9.0,
                    "gender_l": "female",
                    "gender_r": "female",
                }
                for i in range(1, 5)
            ]
        )

        db_api = DuckDBAPI()
        settings = create_togo_mpi_settings()
        linker = Linker(db_api.register(patients_df, table_name="patients"), settings)
        filtered_df = db_api.register(star_preds, table_name="star_preds")
        clusters_res = linker.clustering.cluster_pairwise_predictions_at_threshold(
            filtered_df, threshold_match_probability=0.95
        )
        clusters_df = clusters_res.as_pandas_dataframe()

        assert clusters_df["cluster_id"].nunique() == 1
        assert len(clusters_df) == 5

        mpi_map = generate_deterministic_mpi_ids(clusters_df)
        cluster_id = list(mpi_map.keys())[0]
        # Canonical seed: min(['HUB-X', 'SPOKE-1', ...]) -> 'HUB-X'
        expected_seed = "HUB-X"
        expected_uuid = uuid.uuid5(NAMESPACE_TOGO_MPI, f"mpi:{expected_seed}")
        assert mpi_map[cluster_id] == f"TG-MPI-{expected_uuid}"


# ==============================================================================
# Challenge 7: Linkage Table Schema Integrity & Parquet Persistence
# ==============================================================================


class TestAdversarialLinkageTableIntegrityAndParquet:
    """Stress tests asserting strict schema invariants and Parquet serialization integrity."""

    def test_canonical_11_column_schema_and_non_nullability(self, tmp_path: Path) -> None:
        """Asserts that all 11 columns exist and key fields satisfy non-null invariants."""
        patients_df = pd.DataFrame(
            [
                {
                    "patient_id": "PAT-META-1",
                    "gender": "male",
                    "source_file": "custom_source.parquet",
                    "source_row": 101,
                    "content_hash": "c" * 64,
                },
                {
                    "patient_id": "PAT-META-2",
                    "gender": "male",
                    "source_file": "custom_source.parquet",
                    "source_row": 102,
                    "content_hash": "d" * 64,
                },
            ]
        )
        clusters_df = pd.DataFrame(
            [
                {"patient_id": "PAT-META-1", "cluster_id": 99},
                {"patient_id": "PAT-META-2", "cluster_id": 99},
            ]
        )
        mpi_map = {99: "TG-MPI-00000000-0000-0000-0000-000000000099"}
        preds = pd.DataFrame(
            [
                {
                    "patient_id_l": "PAT-META-1",
                    "patient_id_r": "PAT-META-2",
                    "match_probability": 0.99,
                    "match_weight": 9.5,
                }
            ]
        )

        linkage_df = build_linkage_table(patients_df, clusters_df, mpi_map, preds)

        # 1. Verify exact 11 columns
        assert list(linkage_df.columns) == LINKAGE_TABLE_COLUMNS

        # 2. Verify non-null invariants
        non_null_fields = [
            "mpi_id",
            "source_patient_id",
            "cluster_id",
            "cluster_size",
            "link_tier",
            "match_probability",
            "source_file",
            "source_row",
            "content_hash",
            "linked_at",
        ]
        for field in non_null_fields:
            assert linkage_df[field].notna().all(), f"Field '{field}' contained unexpected nulls"

        # 3. Test Parquet persistence & round-trip via DuckDB
        out_parquet = tmp_path / "test_linkage_roundtrip.parquet"
        save_linkage_table(linkage_df, output_path=str(out_parquet))
        assert out_parquet.exists()

        con = duckdb.connect()
        read_df = con.execute(f"SELECT * FROM read_parquet('{out_parquet}')").fetch_df()
        assert len(read_df) == 2
        assert list(read_df.columns) == LINKAGE_TABLE_COLUMNS
        assert (read_df["source_file"] == "custom_source.parquet").all()
        assert read_df["source_row"].tolist() == [101, 102]
        assert read_df["content_hash"].tolist() == ["c" * 64, "d" * 64]
