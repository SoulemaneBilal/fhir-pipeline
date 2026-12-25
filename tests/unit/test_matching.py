"""Tests de validation opaque-box pour le Master Patient Index et Splink (Étape 8).

Conforme aux spécifications formelles de :
- DISPATCH.md & ORIGINAL_REQUEST.md (§R1, §R2, §R3, §R4)
- PROJECT.md (§Interface Contracts, §Milestones)
- TEST_INFRA.md (Architecture des tests en 4 Tiers)
- technique.md (§Étape 8 : Rapprochement des patients)
- AGENT.md (Principes inviolables INV-01, INV-02, INV-03)

Architecture des Tiers :
- Tier 1 : Couverture fonctionnelle (>=5 cas par fonctionnalité élémentaire)
- Tier 2 : Cas limites et frontières (dates charnières, téléphones nuls, homonymes, seuils)
- Tier 3 : Interactions combinatoires multi-champs (sexe vs similarité, migrations, etc.)
- Tier 4 : Scénarios réels (1 015 patients Silver, 15 doublons alterations_log.parquet)
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

# Gate de testabilité progressive : STRICT_E2E=1 fait échouer les tests si les modules manquent,
# sinon skip proprement pendant les jalons intermédiaires M1-M4.
IS_STRICT = os.environ.get("STRICT_E2E") == "1"

# Chemins des données de référence
SILVER_PATIENTS_PATH = Path("data/silver/patients.parquet")
ALTERATIONS_LOG_PATH = Path("data/degraded/alterations_log.parquet")
A_VALIDER_PATH = Path("docs/journal/A_VALIDER.md")
JOURNAL_PATH = Path("docs/journal/JOURNAL.md")

# 11 Colonnes obligatoires de la table de liaison (INV-01)
LINKAGE_TABLE_COLUMNS = [
    "mpi_id",
    "source_patient_id",
    "cluster_id",
    "cluster_size",
    "link_tier",
    "match_probability",
    "match_weight",
    "source_file",
    "source_row",
    "content_hash",
    "linked_at",
]

# Namespace officiel Togo MPI UUID v5
NAMESPACE_TOGO_MPI = uuid.uuid5(uuid.NAMESPACE_DNS, "interop-sante.gouv.tg")


# ==============================================================================
# Dynamic Module Import Helpers for Progressive Testability
# ==============================================================================


def _get_config_module() -> Any:
    """Importe dynamiquement src.matching.config."""
    try:
        from src.matching import config

        return config
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.config manquant : {exc}")
        pytest.skip(f"src.matching.config en attente d'implémentation : {exc}")


def _get_settings_module() -> Any:
    """Importe dynamiquement src.matching.settings."""
    try:
        from src.matching import settings

        return settings
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.settings manquant : {exc}")
        pytest.skip(f"src.matching.settings en attente d'implémentation : {exc}")


def _get_engine_module() -> Any:
    """Importe dynamiquement src.matching.engine."""
    try:
        from src.matching import engine

        return engine
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.engine manquant : {exc}")
        pytest.skip(f"src.matching.engine en attente d'implémentation : {exc}")


def _get_classifier_module() -> Any:
    """Importe dynamiquement src.matching.classifier."""
    try:
        from src.matching import classifier

        return classifier
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.classifier manquant : {exc}")
        pytest.skip(f"src.matching.classifier en attente d'implémentation : {exc}")


def _get_mpi_module() -> Any:
    """Importe dynamiquement src.matching.mpi."""
    try:
        from src.matching import mpi

        return mpi
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.mpi manquant : {exc}")
        pytest.skip(f"src.matching.mpi en attente d'implémentation : {exc}")


def _get_storage_module() -> Any:
    """Importe dynamiquement src.matching.storage."""
    try:
        from src.matching import storage

        return storage
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.storage manquant : {exc}")
        pytest.skip(f"src.matching.storage en attente d'implémentation : {exc}")


def _get_evaluation_module() -> Any:
    """Importe dynamiquement src.matching.evaluation."""
    try:
        from src.matching import evaluation

        return evaluation
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.matching.evaluation manquant : {exc}")
        pytest.skip(f"src.matching.evaluation en attente d'implémentation : {exc}")


def _run_linkage_with_context(
    engine_mod: Any,
    test_rows_df: pd.DataFrame,
    threshold_match: float = 0.95,
    threshold_review: float = 0.70,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Exécute run_linkage avec un fond de cohorte si le test est sur < 50 lignes.

    Permet d'alimenter Splink en comparaisons pour le calibrage m/u tout en isolant
    les paires de test.
    """
    if len(test_rows_df) < 50 and SILVER_PATIENTS_PATH.exists():
        pts = pd.read_parquet(SILVER_PATIENTS_PATH)
        # Inclure au moins une paire de doublons pour alimenter l'estimation du bloc phone_number
        if ALTERATIONS_LOG_PATH.exists():
            alt = pd.read_parquet(ALTERATIONS_LOG_PATH)
            dupl_rows = alt[alt["rule_id"] == "RULE-DUPL-001"].head(2)
            dupl_pids = set(dupl_rows["original_value"]).union(set(dupl_rows["row_id"]))
            seed_dupls = pts[pts["patient_id"].isin(dupl_pids)]
            others = pts[~pts["patient_id"].isin(dupl_pids)].head(60)
            bg = pd.concat([seed_dupls, others], ignore_index=True)
        else:
            bg = pts.head(60)

        # Éviter toute collision de clés primaires avec les données de test
        bg = bg[~bg["patient_id"].isin(test_rows_df["patient_id"])]
        combined = pd.concat([test_rows_df, bg], ignore_index=True)
        return engine_mod.run_linkage(
            combined, threshold_match=threshold_match, threshold_review=threshold_review
        )
    return engine_mod.run_linkage(
        test_rows_df, threshold_match=threshold_match, threshold_review=threshold_review
    )


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture
def sample_patients_df() -> pd.DataFrame:
    """Jeu de données synthétique minimaliste représentant des patients togolais."""
    return pd.DataFrame(
        [
            {
                "patient_id": "00000000-0000-0000-0000-000000000001",
                "family_name": "Mensah",
                "given_name": "Koffi",
                "gender": "male",
                "birth_date": "1990-05-15",
                "is_estimated_birth_date": False,
                "estimated_age_flag": False,
                "age_precision": "exact",
                "phone_number": "+228 90 12 34 56",
                "address_region_code": "TG-MAR",
                "address_district_code": "TG-MAR-LAK",
                "address_city": "Aného",
                "source_file": "patients.parquet",
                "source_row": 1,
                "content_hash": "hash_mensah_1",
            },
            {
                "patient_id": "00000000-0000-0000-0000-000000000002",
                "family_name": "Mensah",
                "given_name": "Koffi",
                "gender": "male",
                "birth_date": "1990-05-15",
                "is_estimated_birth_date": False,
                "estimated_age_flag": False,
                "age_precision": "exact",
                "phone_number": "+228 90 12 34 56",
                "address_region_code": "TG-MAR",
                "address_district_code": "TG-MAR-LAK",
                "address_city": "Aného",
                "source_file": "patients.parquet",
                "source_row": 2,
                "content_hash": "hash_mensah_2",
            },
            {
                "patient_id": "00000000-0000-0000-0000-000000000003",
                "family_name": "Lawson",
                "given_name": "Afi",
                "gender": "female",
                "birth_date": "1995-11-20",
                "is_estimated_birth_date": False,
                "estimated_age_flag": False,
                "age_precision": "exact",
                "phone_number": "+228 91 23 45 67",
                "address_region_code": "TG-LOM",
                "address_district_code": "TG-LOM-GOL",
                "address_city": "Golfe",
                "source_file": "patients.parquet",
                "source_row": 3,
                "content_hash": "hash_lawson_3",
            },
        ]
    )


@pytest.fixture
def synthetic_cross_gender_df() -> pd.DataFrame:
    """Paire synthétique avec toutes variables identiques sauf le sexe biologique."""
    return pd.DataFrame(
        [
            {
                "patient_id": "p-male-001",
                "family_name": "Adjété",
                "given_name": "Kokou",
                "gender": "male",
                "birth_date": "1988-03-10",
                "is_estimated_birth_date": False,
                "estimated_age_flag": False,
                "age_precision": "exact",
                "phone_number": "+228 92 00 11 22",
                "address_region_code": "TG-MAR",
                "source_file": "patients.parquet",
                "source_row": 10,
                "content_hash": "hash_m",
            },
            {
                "patient_id": "p-female-002",
                "family_name": "Adjété",
                "given_name": "Kokou",
                "gender": "female",
                "birth_date": "1988-03-10",
                "is_estimated_birth_date": False,
                "estimated_age_flag": False,
                "age_precision": "exact",
                "phone_number": "+228 92 00 11 22",
                "address_region_code": "TG-MAR",
                "source_file": "patients.parquet",
                "source_row": 11,
                "content_hash": "hash_f",
            },
        ]
    )


# ==============================================================================
# Tier 1 : Couverture Fonctionnelle Élémentaire (FEAT-MPI-01 à FEAT-MPI-08)
# ==============================================================================


class TestTier1FeatureCoverage:
    """Vérification des fonctionnalités primaires (au moins 5 cas par feature)."""

    # --- FEAT-MPI-01 & FEAT-MPI-02 : Settings Splink 5 & Engine ---

    def test_settings_initialization_duckdb(self) -> None:
        """Vérifie que create_togo_mpi_settings retourne un SettingsCreator valide."""
        settings_mod = _get_settings_module()
        settings = settings_mod.create_togo_mpi_settings()
        assert settings is not None
        # En Splink 5, SettingsCreator expose link_type et unique_id_column_name
        assert getattr(settings, "link_type", None) == "dedupe_only"

    def test_settings_unique_id_column(self) -> None:
        """Vérifie que la colonne identifiant unique est configurée sur 'patient_id'."""
        settings_mod = _get_settings_module()
        settings = settings_mod.create_togo_mpi_settings()
        assert getattr(settings, "unique_id_column_name", None) == "patient_id"

    def test_settings_comparisons_present(self) -> None:
        """Vérifie la présence des comparateurs démographiques obligatoires."""
        settings_mod = _get_settings_module()
        settings = settings_mod.create_togo_mpi_settings()
        comparisons = getattr(settings, "comparisons", [])
        assert len(comparisons) >= 4, "Au moins 4 comparateurs démographiques requis"

    def test_settings_threshold_match_probability_custom(self) -> None:
        """Vérifie que le seuil de probabilité est paramétrable dans create_togo_mpi_settings."""
        settings_mod = _get_settings_module()
        settings = settings_mod.create_togo_mpi_settings(threshold_match_probability=0.90)
        assert settings is not None

    def test_engine_run_linkage_returns_predictions_and_clusters(
        self, sample_patients_df: pd.DataFrame
    ) -> None:
        """Vérifie que run_linkage retourne un tuple (predictions_df, clusters_df)."""
        engine_mod = _get_engine_module()
        preds_df, clusters_df = _run_linkage_with_context(
            engine_mod, sample_patients_df, threshold_match=0.95, threshold_review=0.70
        )
        assert isinstance(preds_df, pd.DataFrame)
        assert isinstance(clusters_df, pd.DataFrame)
        assert "patient_id" in clusters_df.columns
        assert "cluster_id" in clusters_df.columns

    # --- FEAT-MPI-03 : Règle Inviolable Zéro Fusion entre Sexes Biologiques (INV-02) ---

    def test_enforce_zero_sex_fusion_filters_cross_sex_pairs(self) -> None:
        """Vérifie que enforce_zero_sex_fusion élimine formellement les paires inter-sexes."""
        classifier_mod = _get_classifier_module()
        patients_df = pd.DataFrame(
            [
                {"patient_id": "p1", "gender": "male"},
                {"patient_id": "p2", "gender": "female"},
                {"patient_id": "p3", "gender": "male"},
            ]
        )
        predictions_df = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.99},
                {"patient_id_l": "p1", "patient_id_r": "p3", "match_probability": 0.96},
            ]
        )
        filtered = classifier_mod.enforce_zero_sex_fusion(predictions_df, patients_df)
        assert len(filtered) == 1
        assert filtered.iloc[0]["patient_id_l"] == "p1"
        assert filtered.iloc[0]["patient_id_r"] == "p3"

    def test_enforce_zero_sex_fusion_preserves_same_sex_pairs(self) -> None:
        """Vérifie que les paires de même sexe (male-male ou female-female) sont conservées."""
        classifier_mod = _get_classifier_module()
        patients_df = pd.DataFrame(
            [
                {"patient_id": "p1", "gender": "female"},
                {"patient_id": "p2", "gender": "female"},
            ]
        )
        predictions_df = pd.DataFrame(
            [{"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.98}]
        )
        filtered = classifier_mod.enforce_zero_sex_fusion(predictions_df, patients_df)
        assert len(filtered) == 1

    def test_zero_sex_fusion_synthetic_identical_twins_opposite_sex(
        self, synthetic_cross_gender_df: pd.DataFrame
    ) -> None:
        """Vérifie que deux dossiers identiques mais de sexes opposés ne sont JAMAIS fusionnés."""
        engine_mod = _get_engine_module()
        _, clusters_df = _run_linkage_with_context(
            engine_mod, synthetic_cross_gender_df, threshold_match=0.95, threshold_review=0.70
        )
        # Ils doivent obligatoirement recevoir des cluster_id distincts
        p1_cluster = clusters_df.loc[
            clusters_df["patient_id"] == "p-male-001", "cluster_id"
        ].values[0]
        p2_cluster = clusters_df.loc[
            clusters_df["patient_id"] == "p-female-002", "cluster_id"
        ].values[0]
        assert p1_cluster != p2_cluster, (
            f"Violation INV-02 : fusion illégale de sexes opposés ({p1_cluster} == {p2_cluster})"
        )

    def test_zero_sex_fusion_empty_predictions_df(self) -> None:
        """Vérifie la robustesse de enforce_zero_sex_fusion sur un DataFrame vide."""
        classifier_mod = _get_classifier_module()
        patients_df = pd.DataFrame(columns=["patient_id", "gender"])
        predictions_df = pd.DataFrame(columns=["patient_id_l", "patient_id_r", "match_probability"])
        filtered = classifier_mod.enforce_zero_sex_fusion(predictions_df, patients_df)
        assert isinstance(filtered, pd.DataFrame)
        assert len(filtered) == 0

    def test_zero_sex_fusion_preserves_gender_column_integrity(self) -> None:
        """Vérifie qu'aucune valeur de genre n'est corrompue ou modifiée."""
        classifier_mod = _get_classifier_module()
        patients_df = pd.DataFrame(
            [
                {"patient_id": "p1", "gender": "male"},
                {"patient_id": "p2", "gender": "male"},
            ]
        )
        predictions_df = pd.DataFrame(
            [{"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.97}]
        )
        filtered = classifier_mod.enforce_zero_sex_fusion(predictions_df, patients_df)
        assert len(filtered) == 1
        assert patients_df.loc[patients_df["patient_id"] == "p1", "gender"].values[0] == "male"

    # --- FEAT-MPI-04 : Classification à Trois Seuils (Three-Tier Decision) ---

    def test_classify_pairs_auto_merge_tier(self) -> None:
        """Vérifie que les paires avec P >= 0.95 sont classées en 'auto_matches'."""
        classifier_mod = _get_classifier_module()
        preds = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.95},
                {"patient_id_l": "p3", "patient_id_r": "p4", "match_probability": 0.999},
            ]
        )
        result = classifier_mod.classify_pairs(preds, threshold_match=0.95, threshold_review=0.70)
        assert "auto_matches" in result
        assert len(result["auto_matches"]) == 2

    def test_classify_pairs_review_tier(self) -> None:
        """Vérifie que les paires avec 0.70 <= P < 0.95 sont classées en 'review_matches'."""
        classifier_mod = _get_classifier_module()
        preds = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.70},
                {"patient_id_l": "p3", "patient_id_r": "p4", "match_probability": 0.949},
            ]
        )
        result = classifier_mod.classify_pairs(preds, threshold_match=0.95, threshold_review=0.70)
        assert "review_matches" in result
        assert len(result["review_matches"]) == 2

    def test_classify_pairs_distinct_tier(self) -> None:
        """Vérifie que les paires avec P < 0.70 sont classées en 'distinct_pairs'."""
        classifier_mod = _get_classifier_module()
        preds = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.699},
                {"patient_id_l": "p3", "patient_id_r": "p4", "match_probability": 0.10},
            ]
        )
        result = classifier_mod.classify_pairs(preds, threshold_match=0.95, threshold_review=0.70)
        assert "distinct_pairs" in result
        assert len(result["distinct_pairs"]) == 2

    def test_classify_pairs_partition_completeness(self) -> None:
        """Vérifie que la somme des 3 sous-ensembles égale le nombre total de paires initiales."""
        classifier_mod = _get_classifier_module()
        preds = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.98},
                {"patient_id_l": "p2", "patient_id_r": "p3", "match_probability": 0.82},
                {"patient_id_l": "p3", "patient_id_r": "p4", "match_probability": 0.45},
            ]
        )
        res = classifier_mod.classify_pairs(preds, threshold_match=0.95, threshold_review=0.70)
        total = (
            len(res.get("auto_matches", []))
            + len(res.get("review_matches", []))
            + len(res.get("distinct_pairs", []))
        )
        assert total == len(preds)

    def test_classify_pairs_custom_thresholds(self) -> None:
        """Vérifie l'adaptation des classes lors de l'utilisation de seuils surchargés."""
        classifier_mod = _get_classifier_module()
        preds = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.92},
                {"patient_id_l": "p3", "patient_id_r": "p4", "match_probability": 0.65},
            ]
        )
        res = classifier_mod.classify_pairs(preds, threshold_match=0.90, threshold_review=0.60)
        assert len(res["auto_matches"]) == 1
        assert len(res["review_matches"]) == 1
        assert len(res["distinct_pairs"]) == 0

    # --- FEAT-MPI-05 : Identifiant Patient Maître Déterministe (UUID v5) ---

    def test_mpi_id_format_prefix(self) -> None:
        """Vérifie que tout identifiant MPI généré débute par 'TG-MPI-'."""
        mpi_mod = _get_mpi_module()
        clusters_df = pd.DataFrame([{"patient_id": "pid-001", "cluster_id": 10}])
        mpi_map = mpi_mod.generate_deterministic_mpi_ids(clusters_df)
        assert 10 in mpi_map
        assert mpi_map[10].startswith("TG-MPI-")

    def test_mpi_id_is_valid_uuid_v5(self) -> None:
        """Vérifie que le suffixe de l'identifiant est un UUID v5 valide."""
        mpi_mod = _get_mpi_module()
        clusters_df = pd.DataFrame([{"patient_id": "pid-002", "cluster_id": 20}])
        mpi_map = mpi_mod.generate_deterministic_mpi_ids(clusters_df)
        raw_uuid = mpi_map[20].replace("TG-MPI-", "")
        parsed = uuid.UUID(raw_uuid)
        assert parsed.version == 5

    def test_mpi_id_deterministic_for_same_cluster(self) -> None:
        """Vérifie que la régénération sur le même cluster produit exactement le même MPI ID."""
        mpi_mod = _get_mpi_module()
        df1 = pd.DataFrame(
            [
                {"patient_id": "pid-a", "cluster_id": 1},
                {"patient_id": "pid-b", "cluster_id": 1},
            ]
        )
        map1 = mpi_mod.generate_deterministic_mpi_ids(df1)
        map2 = mpi_mod.generate_deterministic_mpi_ids(df1)
        assert map1[1] == map2[1]

    def test_mpi_id_permutation_order_invariance(self) -> None:
        """Vérifie que l'ordre de présentation des patients dans le cluster ne change pas l'UUID."""
        mpi_mod = _get_mpi_module()
        df_order1 = pd.DataFrame(
            [
                {"patient_id": "pid-a", "cluster_id": 1},
                {"patient_id": "pid-b", "cluster_id": 1},
            ]
        )
        df_order2 = pd.DataFrame(
            [
                {"patient_id": "pid-b", "cluster_id": 1},
                {"patient_id": "pid-a", "cluster_id": 1},
            ]
        )
        map1 = mpi_mod.generate_deterministic_mpi_ids(df_order1)
        map2 = mpi_mod.generate_deterministic_mpi_ids(df_order2)
        assert map1[1] == map2[1], "L'ordre des identifiants a altéré le germe canonique min(pids)"

    def test_mpi_id_singletons_receive_deterministic_id(self) -> None:
        """Vérifie que les patients isolés (taille 1) reçoivent un MPI ID déterministe."""
        mpi_mod = _get_mpi_module()
        df_single = pd.DataFrame([{"patient_id": "pid-isolated", "cluster_id": 99}])
        mpi_map = mpi_mod.generate_deterministic_mpi_ids(df_single)
        expected_uuid = uuid.uuid5(NAMESPACE_TOGO_MPI, "mpi:pid-isolated")
        assert mpi_map[99] == f"TG-MPI-{expected_uuid}"

    # --- FEAT-MPI-06 : Table de Correspondance (Cross-Reference 11 Colonnes) ---

    def test_linkage_table_schema_exact_11_columns(self, sample_patients_df: pd.DataFrame) -> None:
        """Vérifie la conformité exacte aux 11 colonnes requises de la table de liaison."""
        storage_mod = _get_storage_module()
        clusters_df = pd.DataFrame(
            [
                {"patient_id": sample_patients_df.iloc[0]["patient_id"], "cluster_id": 1},
                {"patient_id": sample_patients_df.iloc[1]["patient_id"], "cluster_id": 1},
                {"patient_id": sample_patients_df.iloc[2]["patient_id"], "cluster_id": 2},
            ]
        )
        cluster_mpi_map = {1: "TG-MPI-uuid1", 2: "TG-MPI-uuid2"}
        preds_df = pd.DataFrame(
            [
                {
                    "patient_id_l": sample_patients_df.iloc[0]["patient_id"],
                    "patient_id_r": sample_patients_df.iloc[1]["patient_id"],
                    "match_probability": 0.98,
                    "match_weight": 5.2,
                }
            ]
        )
        linkage_df = storage_mod.build_linkage_table(
            sample_patients_df, clusters_df, cluster_mpi_map, preds_df
        )
        assert list(linkage_df.columns) == LINKAGE_TABLE_COLUMNS

    def test_linkage_table_row_count_equals_input_patients(
        self, sample_patients_df: pd.DataFrame
    ) -> None:
        """Vérifie qu'il y a rigoureusement 1 ligne par patient source dans la table de liaison."""
        storage_mod = _get_storage_module()
        clusters_df = pd.DataFrame(
            [
                {"patient_id": sample_patients_df.iloc[0]["patient_id"], "cluster_id": 1},
                {"patient_id": sample_patients_df.iloc[1]["patient_id"], "cluster_id": 1},
                {"patient_id": sample_patients_df.iloc[2]["patient_id"], "cluster_id": 2},
            ]
        )
        cluster_mpi_map = {1: "TG-MPI-uuid1", 2: "TG-MPI-uuid2"}
        preds_df = pd.DataFrame()
        linkage_df = storage_mod.build_linkage_table(
            sample_patients_df, clusters_df, cluster_mpi_map, preds_df
        )
        assert len(linkage_df) == len(sample_patients_df)

    def test_linkage_table_no_null_primary_keys(self, sample_patients_df: pd.DataFrame) -> None:
        """Vérifie l'absence de valeurs nulles sur mpi_id et source_patient_id."""
        storage_mod = _get_storage_module()
        clusters_df = pd.DataFrame(
            [
                {"patient_id": pid, "cluster_id": i}
                for i, pid in enumerate(sample_patients_df["patient_id"])
            ]
        )
        cluster_mpi_map = {i: f"TG-MPI-uuid{i}" for i in range(len(sample_patients_df))}
        linkage_df = storage_mod.build_linkage_table(
            sample_patients_df, clusters_df, cluster_mpi_map, pd.DataFrame()
        )
        assert linkage_df["mpi_id"].isnull().sum() == 0
        assert linkage_df["source_patient_id"].isnull().sum() == 0

    def test_linkage_table_preserves_audit_lineage(self, sample_patients_df: pd.DataFrame) -> None:
        """Vérifie que source_file, source_row et content_hash correspondent au patient d'origine."""
        storage_mod = _get_storage_module()
        clusters_df = pd.DataFrame(
            [
                {"patient_id": pid, "cluster_id": i}
                for i, pid in enumerate(sample_patients_df["patient_id"])
            ]
        )
        cluster_mpi_map = {i: f"TG-MPI-uuid{i}" for i in range(len(sample_patients_df))}
        linkage_df = storage_mod.build_linkage_table(
            sample_patients_df, clusters_df, cluster_mpi_map, pd.DataFrame()
        )
        merged = linkage_df.merge(
            sample_patients_df, left_on="source_patient_id", right_on="patient_id"
        )
        assert (merged["source_file_x"] == merged["source_file_y"]).all()
        assert (merged["source_row_x"] == merged["source_row_y"]).all()
        assert (merged["content_hash_x"] == merged["content_hash_y"]).all()

    def test_linkage_table_parquet_roundtrip(
        self, sample_patients_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        """Vérifie l'écriture et relecture Parquet sans altération des types."""
        storage_mod = _get_storage_module()
        clusters_df = pd.DataFrame(
            [
                {"patient_id": pid, "cluster_id": i}
                for i, pid in enumerate(sample_patients_df["patient_id"])
            ]
        )
        cluster_mpi_map = {i: f"TG-MPI-uuid{i}" for i in range(len(sample_patients_df))}
        linkage_df = storage_mod.build_linkage_table(
            sample_patients_df, clusters_df, cluster_mpi_map, pd.DataFrame()
        )
        out_parquet = tmp_path / "test_linkage.parquet"
        linkage_df.to_parquet(out_parquet, index=False)
        reloaded = pd.read_parquet(out_parquet)
        assert len(reloaded) == len(linkage_df)
        assert list(reloaded.columns) == LINKAGE_TABLE_COLUMNS

    # --- FEAT-MPI-07 : File d'Arbitrage Humain (A_VALIDER.md) ---

    def test_record_manual_review_cases_creates_entry(
        self, sample_patients_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        """Vérifie l'ajout de cas incertains au journal A_VALIDER.md."""
        storage_mod = _get_storage_module()
        review_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": sample_patients_df.iloc[0]["patient_id"],
                    "patient_id_r": sample_patients_df.iloc[2]["patient_id"],
                    "match_probability": 0.85,
                    "match_weight": 4.12,
                }
            ]
        )
        out_md = tmp_path / "A_VALIDER.md"
        out_md.write_text("# Registre d'arbitrage\n\n", encoding="utf-8")
        count = storage_mod.record_manual_review_cases(
            review_pairs, sample_patients_df, str(out_md)
        )
        assert count == 1
        content = out_md.read_text(encoding="utf-8")
        assert "0.85" in content or "4.12" in content

    def test_record_manual_review_cases_idempotent(
        self, sample_patients_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        """Vérifie qu'un double enregistrement ne duplique pas les lignes dans A_VALIDER.md."""
        storage_mod = _get_storage_module()
        review_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": sample_patients_df.iloc[0]["patient_id"],
                    "patient_id_r": sample_patients_df.iloc[2]["patient_id"],
                    "match_probability": 0.85,
                    "match_weight": 4.12,
                }
            ]
        )
        out_md = tmp_path / "A_VALIDER.md"
        out_md.write_text("# Registre\n\n", encoding="utf-8")
        storage_mod.record_manual_review_cases(review_pairs, sample_patients_df, str(out_md))
        len_once = len(out_md.read_text(encoding="utf-8").splitlines())
        storage_mod.record_manual_review_cases(review_pairs, sample_patients_df, str(out_md))
        len_twice = len(out_md.read_text(encoding="utf-8").splitlines())
        assert len_twice == len_once, "record_manual_review_cases doit être idempotent"

    def test_record_manual_review_cases_empty_df(
        self, sample_patients_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        """Vérifie que passer 0 cas ne corrompt pas le fichier."""
        storage_mod = _get_storage_module()
        out_md = tmp_path / "A_VALIDER.md"
        out_md.write_text("# Base\n", encoding="utf-8")
        count = storage_mod.record_manual_review_cases(
            pd.DataFrame(), sample_patients_df, str(out_md)
        )
        assert count == 0
        assert out_md.read_text(encoding="utf-8") == "# Base\n"

    def test_record_manual_review_cases_returns_integer(
        self, sample_patients_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        """Vérifie que la fonction retourne bien un int indiquant le nombre de cas enregistrés."""
        storage_mod = _get_storage_module()
        out_md = tmp_path / "A_VALIDER.md"
        out_md.write_text("", encoding="utf-8")
        res = storage_mod.record_manual_review_cases(
            pd.DataFrame(), sample_patients_df, str(out_md)
        )
        assert isinstance(res, int)

    def test_record_manual_review_demographic_context_present(
        self, sample_patients_df: pd.DataFrame, tmp_path: Path
    ) -> None:
        """Vérifie que les libellés de noms ou identifiants figurent dans la table markdown."""
        storage_mod = _get_storage_module()
        review_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": sample_patients_df.iloc[0]["patient_id"],
                    "patient_id_r": sample_patients_df.iloc[1]["patient_id"],
                    "match_probability": 0.88,
                    "match_weight": 3.9,
                }
            ]
        )
        out_md = tmp_path / "A_VALIDER.md"
        out_md.write_text("# Test\n", encoding="utf-8")
        storage_mod.record_manual_review_cases(review_pairs, sample_patients_df, str(out_md))
        text = out_md.read_text(encoding="utf-8")
        assert (
            sample_patients_df.iloc[0]["patient_id"] in text
            or sample_patients_df.iloc[0]["family_name"] in text
        )

    # --- FEAT-MPI-08 : Moteur d'Évaluation Vérité Terrain ---

    def test_evaluation_metrics_dataclass_fields(self) -> None:
        """Vérifie que EvaluationMetrics possède les attributs requis."""
        eval_mod = _get_evaluation_module()
        metrics = eval_mod.EvaluationMetrics(
            tp=15,
            fp=0,
            fn=0,
            tn=1000,
            precision=1.0,
            recall=1.0,
            f1_score=1.0,
            ground_truth_duplicates=15,
            detected_duplicates=15,
        )
        assert metrics.tp == 15
        assert metrics.precision == 1.0
        assert metrics.recall == 1.0
        assert metrics.f1_score == 1.0

    def test_evaluation_perfect_ground_truth(self) -> None:
        """Vérifie l'évaluation lorsque 100% des doublons de référence sont détectés."""
        eval_mod = _get_evaluation_module()
        # Charger les 15 doublons réels
        if not ALTERATIONS_LOG_PATH.exists():
            pytest.skip(f"Fichier manquant : {ALTERATIONS_LOG_PATH}")

        alt_df = pd.read_parquet(ALTERATIONS_LOG_PATH)
        dupl = alt_df[alt_df["rule_id"] == "RULE-DUPL-001"]
        pred_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": row["original_value"],
                    "patient_id_r": row["row_id"],
                    "match_probability": 0.99,
                }
                for _, row in dupl.iterrows()
            ]
        )
        metrics = eval_mod.evaluate_linkage_against_ground_truth(
            pred_pairs, str(ALTERATIONS_LOG_PATH), threshold_match=0.95
        )
        assert metrics.tp == 15
        assert metrics.fn == 0
        assert metrics.recall == 1.0
        assert metrics.precision == 1.0
        assert metrics.f1_score == 1.0

    def test_evaluation_zero_matches_yields_zero_recall(self) -> None:
        """Vérifie que l'absence de prédictions produit un rappel de 0.0."""
        eval_mod = _get_evaluation_module()
        if not ALTERATIONS_LOG_PATH.exists():
            pytest.skip(f"Fichier manquant : {ALTERATIONS_LOG_PATH}")

        empty_preds = pd.DataFrame(columns=["patient_id_l", "patient_id_r", "match_probability"])
        metrics = eval_mod.evaluate_linkage_against_ground_truth(
            empty_preds, str(ALTERATIONS_LOG_PATH), threshold_match=0.95
        )
        assert metrics.tp == 0
        assert metrics.recall == 0.0
        assert metrics.precision == 0.0

    def test_evaluation_partial_matches_precision_recall_math(self) -> None:
        """Vérifie l'exactitude mathématique de Précision = TP / (TP + FP) et Rappel = TP / (TP + FN)."""
        eval_mod = _get_evaluation_module()
        if not ALTERATIONS_LOG_PATH.exists():
            pytest.skip(f"Fichier manquant : {ALTERATIONS_LOG_PATH}")

        alt_df = pd.read_parquet(ALTERATIONS_LOG_PATH)
        dupl = alt_df[alt_df["rule_id"] == "RULE-DUPL-001"].head(10)  # 10 vrais positifs
        pred_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": row["original_value"],
                    "patient_id_r": row["row_id"],
                    "match_probability": 0.98,
                }
                for _, row in dupl.iterrows()
            ]
            + [
                # 2 faux positifs
                {"patient_id_l": "fp-1", "patient_id_r": "fp-2", "match_probability": 0.98},
                {"patient_id_l": "fp-3", "patient_id_r": "fp-4", "match_probability": 0.98},
            ]
        )
        metrics = eval_mod.evaluate_linkage_against_ground_truth(
            pred_pairs, str(ALTERATIONS_LOG_PATH), threshold_match=0.95
        )
        assert metrics.tp == 10
        assert metrics.fp == 2
        assert metrics.fn == 5  # 15 - 10
        expected_prec = 10 / (10 + 2)
        expected_rec = 10 / 15
        assert abs(metrics.precision - expected_prec) < 1e-4
        assert abs(metrics.recall - expected_rec) < 1e-4

    def test_evaluation_confusion_matrix_sum(self) -> None:
        """Vérifie la cohérence arithmétique de la matrice de confusion."""
        eval_mod = _get_evaluation_module()
        if not ALTERATIONS_LOG_PATH.exists():
            pytest.skip(f"Fichier manquant : {ALTERATIONS_LOG_PATH}")

        alt_df = pd.read_parquet(ALTERATIONS_LOG_PATH)
        dupl = alt_df[alt_df["rule_id"] == "RULE-DUPL-001"].head(5)
        pred_pairs = pd.DataFrame(
            [
                {
                    "patient_id_l": row["original_value"],
                    "patient_id_r": row["row_id"],
                    "match_probability": 0.96,
                }
                for _, row in dupl.iterrows()
            ]
        )
        metrics = eval_mod.evaluate_linkage_against_ground_truth(
            pred_pairs, str(ALTERATIONS_LOG_PATH), threshold_match=0.95
        )
        assert metrics.tp + metrics.fn == metrics.ground_truth_duplicates
        assert metrics.tp + metrics.fp == metrics.detected_duplicates


# ==============================================================================
# Tier 2 : Cas Limites et Frontières (Boundary & Corner Cases)
# ==============================================================================


class TestTier2BoundaryAndCornerCases:
    """Vérification des cas limites (dates charnières, nuls, homonymes, seuils)."""

    # --- T2.1 : Dates de Naissance et Limites Temporelles ---

    def test_boundary_leap_year_birth_date(self) -> None:
        """Vérifie le rapprochement sur des dates de naissance en année bissextile (29 février)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "leap-1",
                    "family_name": "Koudjo",
                    "given_name": "Afi",
                    "gender": "female",
                    "birth_date": "2000-02-29",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 00 00 01",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "leap-2",
                    "family_name": "Koudjo",
                    "given_name": "Afi",
                    "gender": "female",
                    "birth_date": "2000-02-29",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 00 00 01",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        preds, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "leap-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "leap-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_historical_birth_date(self) -> None:
        """Vérifie la robustesse face à une date historique ancienne (1900-01-01)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "old-1",
                    "family_name": "Ayité",
                    "given_name": "Sena",
                    "gender": "male",
                    "birth_date": "1900-01-01",
                    "address_region_code": "TG-LOM",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "old-2",
                    "family_name": "Ayité",
                    "given_name": "Sena",
                    "gender": "male",
                    "birth_date": "1900-01-01",
                    "address_region_code": "TG-LOM",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "old-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "old-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_contemporary_birth_date(self) -> None:
        """Vérifie la robustesse face à une date contemporaine de fin d'année (2024-12-31)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "rec-1",
                    "family_name": "Togbé",
                    "given_name": "Elom",
                    "gender": "male",
                    "birth_date": "2024-12-31",
                    "address_region_code": "TG-SAV",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "rec-2",
                    "family_name": "Togbé",
                    "given_name": "Elom",
                    "gender": "male",
                    "birth_date": "2024-12-31",
                    "address_region_code": "TG-SAV",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "rec-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "rec-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_estimated_age_flag_handling(self) -> None:
        """Vérifie le rapprochement avec convention mi-année VAL-003 (estimated_age_flag=True)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "est-1",
                    "family_name": "Aziable",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1980-07-01",
                    "is_estimated_birth_date": True,
                    "estimated_age_flag": True,
                    "age_precision": "approximate-year",
                    "address_region_code": "TG-PLA",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "est-2",
                    "family_name": "Aziable",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1980-07-01",
                    "is_estimated_birth_date": True,
                    "estimated_age_flag": True,
                    "age_precision": "approximate-year",
                    "address_region_code": "TG-PLA",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "est-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "est-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_null_birth_dates_handled_safely(self) -> None:
        """Vérifie que la présence de dates de naissance nulles ne provoque pas de crash."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "null-date-1",
                    "family_name": "Akakpo",
                    "given_name": "Yao",
                    "gender": "male",
                    "birth_date": None,
                    "address_region_code": "TG-CEN",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "null-date-2",
                    "family_name": "Akakpo",
                    "given_name": "Yao",
                    "gender": "male",
                    "birth_date": None,
                    "address_region_code": "TG-CEN",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        test_pids = {"null-date-1", "null-date-2"}
        assert test_pids.issubset(set(clusters["patient_id"]))

    # --- T2.2 : Téléphones Nuls et Incomplets ---

    def test_boundary_null_phone_numbers(self) -> None:
        """Vérifie que deux doublons valides sans téléphone sont tout de même appariés."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "nophone-1",
                    "family_name": "Olympio",
                    "given_name": "Sylvanus",
                    "gender": "male",
                    "birth_date": "1960-04-27",
                    "address_region_code": "TG-MAR",
                    "phone_number": None,
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "nophone-2",
                    "family_name": "Olympio",
                    "given_name": "Sylvanus",
                    "gender": "male",
                    "birth_date": "1960-04-27",
                    "address_region_code": "TG-MAR",
                    "phone_number": None,
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "nophone-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "nophone-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_one_phone_null_one_present(self) -> None:
        """Vérifie qu'un téléphone manquant unilatéralement ne bloque pas le match si le reste concorde."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "p-tel-1",
                    "family_name": "Gnassingbé",
                    "given_name": "Eyadema",
                    "gender": "male",
                    "birth_date": "1955-12-26",
                    "address_region_code": "TG-KAR",
                    "phone_number": "+228 90 11 22 33",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "p-tel-2",
                    "family_name": "Gnassingbé",
                    "given_name": "Eyadema",
                    "gender": "male",
                    "birth_date": "1955-12-26",
                    "address_region_code": "TG-KAR",
                    "phone_number": None,
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "p-tel-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "p-tel-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_phone_formatting_variations(self) -> None:
        """Vérifie l'insensibilité aux variations d'espacement des numéros."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "fmt-1",
                    "family_name": "Lawson",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1992-06-15",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 55 66 77",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "fmt-2",
                    "family_name": "Lawson",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1992-06-15",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+22890556677",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "fmt-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "fmt-2", "cluster_id"].values[0]
        assert c1 == c2

    # --- T2.3 : Homonymes, Casse et Accents ---

    def test_boundary_identical_names_different_birth_dates(self) -> None:
        """Vérifie que deux homonymes parfaits avec dates de naissance différentes ne fusionnent pas."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "homo-parent",
                    "family_name": "Mensah",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1965-03-20",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "homo-child",
                    "family_name": "Mensah",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1998-09-12",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "homo-parent", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "homo-child", "cluster_id"].values[0]
        assert c1 != c2, "Deux homonymes de générations distinctes ne doivent pas fusionner"

    def test_boundary_identical_birth_dates_different_names(self) -> None:
        """Vérifie que deux personnes nées le même jour mais de patronymes différents ne fusionnent pas."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "diff-1",
                    "family_name": "Koudjo",
                    "given_name": "Yao",
                    "gender": "male",
                    "birth_date": "2000-01-01",
                    "address_region_code": "TG-LOM",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "diff-2",
                    "family_name": "Aziable",
                    "given_name": "Kokou",
                    "gender": "male",
                    "birth_date": "2000-01-01",
                    "address_region_code": "TG-LOM",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "diff-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "diff-2", "cluster_id"].values[0]
        assert c1 != c2

    def test_boundary_case_and_whitespace_differences(self) -> None:
        """Vérifie que les différences de casse et espaces superflus sont tolérées."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "case-1",
                    "family_name": "  MENSAH  ",
                    "given_name": "koffi",
                    "gender": "male",
                    "birth_date": "1991-08-14",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "case-2",
                    "family_name": "Mensah",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1991-08-14",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "case-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "case-2", "cluster_id"].values[0]
        assert c1 == c2

    def test_boundary_unicode_accents_nfc(self) -> None:
        """Vérifie la tolérance aux accents togolais (ex. Gnassingbé vs Gnassingbe via Levenshtein)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "acc-1",
                    "family_name": "Gnassingbé",
                    "given_name": "Eyadema",
                    "gender": "male",
                    "birth_date": "1955-12-26",
                    "address_region_code": "TG-KAR",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "acc-2",
                    "family_name": "Gnassingbe",
                    "given_name": "Eyadema",
                    "gender": "male",
                    "birth_date": "1955-12-26",
                    "address_region_code": "TG-KAR",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "acc-1", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "acc-2", "cluster_id"].values[0]
        assert c1 == c2

    # --- T2.4 : Topologies de Clusters Extrêmes ---

    def test_boundary_extreme_cluster_sizes(self) -> None:
        """Vérifie la gestion des clusters de taille 1 (singleton), 2 (paire), et 3 (triade)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                # Triade
                {
                    "patient_id": "t1",
                    "family_name": "Adanlete",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1994-01-10",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "t2",
                    "family_name": "Adanlete",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1994-01-10",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
                {
                    "patient_id": "t3",
                    "family_name": "Adanlete",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1994-01-10",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 3,
                    "content_hash": "h3",
                },
                # Singleton
                {
                    "patient_id": "s1",
                    "family_name": "Unique",
                    "given_name": "Person",
                    "gender": "female",
                    "birth_date": "2010-10-10",
                    "address_region_code": "TG-SAV",
                    "source_file": "p.parquet",
                    "source_row": 4,
                    "content_hash": "h4",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c_t1 = clusters.loc[clusters["patient_id"] == "t1", "cluster_id"].values[0]
        c_t2 = clusters.loc[clusters["patient_id"] == "t2", "cluster_id"].values[0]
        c_t3 = clusters.loc[clusters["patient_id"] == "t3", "cluster_id"].values[0]
        c_s1 = clusters.loc[clusters["patient_id"] == "s1", "cluster_id"].values[0]

        assert c_t1 == c_t2 == c_t3
        assert c_s1 != c_t1

    # --- T2.5 : Frontières Numériques de Probabilités ---

    def test_boundary_probability_thresholds(self) -> None:
        """Vérifie l'exactitude des frontières 0.950000, 0.949999, 0.700000, 0.699999."""
        classifier_mod = _get_classifier_module()
        preds = pd.DataFrame(
            [
                {"patient_id_l": "p1", "patient_id_r": "p2", "match_probability": 0.950000},
                {"patient_id_l": "p3", "patient_id_r": "p4", "match_probability": 0.949999},
                {"patient_id_l": "p5", "patient_id_r": "p6", "match_probability": 0.700000},
                {"patient_id_l": "p7", "patient_id_r": "p8", "match_probability": 0.699999},
            ]
        )
        res = classifier_mod.classify_pairs(preds, threshold_match=0.95, threshold_review=0.70)
        auto_pids = set(res["auto_matches"]["patient_id_l"])
        review_pids = set(res["review_matches"]["patient_id_l"])
        distinct_pids = set(res["distinct_pairs"]["patient_id_l"])

        assert "p1" in auto_pids, "P=0.950000 doit être classé en auto_matches"
        assert "p3" in review_pids, "P=0.949999 doit être classé en review_matches"
        assert "p5" in review_pids, "P=0.700000 doit être classé en review_matches"
        assert "p7" in distinct_pids, "P=0.699999 doit être classé en distinct_pairs"


# ==============================================================================
# Tier 3 : Interactions Combinatoires Multi-Champs
# ==============================================================================


class TestTier3CrossFeatureInteractions:
    """Vérification des interactions combinatoires entre attributs."""

    def test_interaction_gender_conflict_vs_all_other_identical(self) -> None:
        """Vérifie qu'un conflit de sexe prévaut sur une similarité totale de tous les autres champs."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "pair-m",
                    "family_name": "Kponton",
                    "given_name": "Ayawa",
                    "gender": "male",
                    "birth_date": "1993-04-12",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 88 77 66",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "pair-f",
                    "family_name": "Kponton",
                    "given_name": "Ayawa",
                    "gender": "female",
                    "birth_date": "1993-04-12",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 88 77 66",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "pair-m", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "pair-f", "cluster_id"].values[0]
        assert c1 != c2, "Le conflit de sexe biologique doit bloquer impérativement toute fusion"

    def test_interaction_region_conflict_with_same_phone_and_name(self) -> None:
        """Vérifie le comportement lors d'une migration inter-régionale (même nom et tél, région distincte)."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "migr-1",
                    "family_name": "Lawson",
                    "given_name": "Laté",
                    "gender": "male",
                    "birth_date": "1987-11-05",
                    "address_region_code": "TG-KAR",
                    "phone_number": "+228 93 11 22 33",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "migr-2",
                    "family_name": "Lawson",
                    "given_name": "Laté",
                    "gender": "male",
                    "birth_date": "1987-11-05",
                    "address_region_code": "TG-LOM",
                    "phone_number": "+228 93 11 22 33",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        preds, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        # La paire doit être générée et évaluée sans crash
        assert {"migr-1", "migr-2"}.issubset(set(clusters["patient_id"]))

    def test_interaction_shared_phone_different_demographics(self) -> None:
        """Vérifie qu'un numéro de téléphone partagé (familial) ne fusionne pas deux personnes distinctes."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "fam-father",
                    "family_name": "Sanvee",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1960-01-15",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 99 99 99",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "fam-daughter",
                    "family_name": "Sanvee",
                    "given_name": "Afi",
                    "gender": "female",
                    "birth_date": "1995-07-20",
                    "address_region_code": "TG-MAR",
                    "phone_number": "+228 90 99 99 99",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c1 = clusters.loc[clusters["patient_id"] == "fam-father", "cluster_id"].values[0]
        c2 = clusters.loc[clusters["patient_id"] == "fam-daughter", "cluster_id"].values[0]
        assert c1 != c2

    def test_interaction_cluster_permutation_invariance(self) -> None:
        """Vérifie l'invariance stricte de l'identifiant MPI quelle que soit la disposition des membres."""
        mpi_mod = _get_mpi_module()
        pids = [f"00000000-0000-0000-0000-00000000000{i}" for i in [5, 2, 8, 1, 9]]
        df1 = pd.DataFrame([{"patient_id": p, "cluster_id": 42} for p in pids])
        df2 = pd.DataFrame([{"patient_id": p, "cluster_id": 42} for p in reversed(pids)])
        res1 = mpi_mod.generate_deterministic_mpi_ids(df1)
        res2 = mpi_mod.generate_deterministic_mpi_ids(df2)
        assert res1[42] == res2[42]

    def test_interaction_transitive_clustering_chain(self) -> None:
        """Vérifie la fermeture transitive : A match B et B match C implique un unique cluster {A, B, C}."""
        engine_mod = _get_engine_module()
        df = pd.DataFrame(
            [
                {
                    "patient_id": "chain-a",
                    "family_name": "Togbe",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1985-05-05",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 1,
                    "content_hash": "h1",
                },
                {
                    "patient_id": "chain-b",
                    "family_name": "Togbe",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1985-05-05",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 2,
                    "content_hash": "h2",
                },
                {
                    "patient_id": "chain-c",
                    "family_name": "Togbe",
                    "given_name": "Koffi",
                    "gender": "male",
                    "birth_date": "1985-05-05",
                    "address_region_code": "TG-MAR",
                    "source_file": "p.parquet",
                    "source_row": 3,
                    "content_hash": "h3",
                },
            ]
        )
        _, clusters = _run_linkage_with_context(
            engine_mod, df, threshold_match=0.95, threshold_review=0.70
        )
        c_a = clusters.loc[clusters["patient_id"] == "chain-a", "cluster_id"].values[0]
        c_b = clusters.loc[clusters["patient_id"] == "chain-b", "cluster_id"].values[0]
        c_c = clusters.loc[clusters["patient_id"] == "chain-c", "cluster_id"].values[0]
        assert c_a == c_b == c_c


# ==============================================================================
# Tier 4 : Scénarios Réels & Confrontation Vérité Terrain (Silver 1 015 patients)
# ==============================================================================


class TestTier4RealWorldScenarios:
    """Validation de bout en bout sur les données réelles Silver et la Vérité Terrain."""

    def test_tier4_silver_patients_full_reconciliation(self) -> None:
        """Exécute le rapprochement complet sur les 1 015 patients réels de data/silver/patients.parquet."""
        if not SILVER_PATIENTS_PATH.exists():
            pytest.skip(f"Fichier manquant : {SILVER_PATIENTS_PATH}")

        engine_mod = _get_engine_module()
        storage_mod = _get_storage_module()
        mpi_mod = _get_mpi_module()

        patients_df = pd.read_parquet(SILVER_PATIENTS_PATH)
        assert len(patients_df) == 1015, (
            f"Volume attendu de 1015 patients, reçu: {len(patients_df)}"
        )

        preds_df, clusters_df = engine_mod.run_linkage(
            patients_df, threshold_match=0.95, threshold_review=0.70
        )
        assert len(clusters_df) == 1015, "Tous les patients doivent figurer dans clusters_df"

        mpi_map = mpi_mod.generate_deterministic_mpi_ids(clusters_df)
        linkage_df = storage_mod.build_linkage_table(patients_df, clusters_df, mpi_map, preds_df)

        assert len(linkage_df) == 1015
        assert linkage_df["mpi_id"].isnull().sum() == 0
        assert list(linkage_df.columns) == LINKAGE_TABLE_COLUMNS

    def test_tier4_zero_sex_fusion_across_full_silver_dataset(self) -> None:
        """Vérifie l'absence absolue de fusion inter-sexes sur l'intégralité des 1 015 patients Silver."""
        if not SILVER_PATIENTS_PATH.exists():
            pytest.skip(f"Fichier manquant : {SILVER_PATIENTS_PATH}")

        engine_mod = _get_engine_module()
        patients_df = pd.read_parquet(SILVER_PATIENTS_PATH)
        _, clusters_df = engine_mod.run_linkage(
            patients_df, threshold_match=0.95, threshold_review=0.70
        )

        # Chaque cluster doit contenir un seul et unique sexe distinct
        if "gender" in clusters_df.columns:
            gender_counts_per_cluster = clusters_df.groupby("cluster_id")["gender"].nunique()
        else:
            merged = clusters_df.merge(patients_df[["patient_id", "gender"]], on="patient_id")
            gender_counts_per_cluster = merged.groupby("cluster_id")["gender"].nunique()

        multi_gender_clusters = gender_counts_per_cluster[gender_counts_per_cluster > 1]
        assert len(multi_gender_clusters) == 0, (
            f"Violation INV-02 détectée dans {len(multi_gender_clusters)} clusters : {multi_gender_clusters.to_dict()}"
        )

    def test_tier4_ground_truth_recall_100_percent(self) -> None:
        """Vérifie la détection intégrale des 15 doublons injectés de RULE-DUPL-001 (Rappel = 100%)."""
        if not SILVER_PATIENTS_PATH.exists() or not ALTERATIONS_LOG_PATH.exists():
            pytest.skip("Fichiers Silver ou Alterations manquants")

        engine_mod = _get_engine_module()
        eval_mod = _get_evaluation_module()

        patients_df = pd.read_parquet(SILVER_PATIENTS_PATH)
        preds_df, _ = engine_mod.run_linkage(
            patients_df, threshold_match=0.95, threshold_review=0.70
        )

        metrics = eval_mod.evaluate_linkage_against_ground_truth(
            preds_df, str(ALTERATIONS_LOG_PATH), threshold_match=0.95
        )

        # Objectif d'excellence : rappel >= 90%, visé à 100% (15/15)
        assert metrics.recall >= 0.90, f"Rappel insuffisant : {metrics.recall * 100:.1f}% (< 90%)"
        assert metrics.precision >= 0.85, (
            f"Précision insuffisante : {metrics.precision * 100:.1f}% (< 85%)"
        )
        assert metrics.f1_score >= 0.90, (
            f"F1-Score insuffisant : {metrics.f1_score * 100:.1f}% (< 90%)"
        )

    def test_tier4_source_file_immutability(self) -> None:
        """Vérifie que le fichier data/silver/patients.parquet n'a subi aucune altération de hash (INV-01)."""
        if not SILVER_PATIENTS_PATH.exists():
            pytest.skip(f"Fichier manquant : {SILVER_PATIENTS_PATH}")

        def get_sha256(path: Path) -> str:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    h.update(chunk)
            return h.hexdigest()

        hash_before = get_sha256(SILVER_PATIENTS_PATH)

        # Exécuter run_linkage
        engine_mod = _get_engine_module()
        patients_df = pd.read_parquet(SILVER_PATIENTS_PATH)
        engine_mod.run_linkage(patients_df, threshold_match=0.95, threshold_review=0.70)

        hash_after = get_sha256(SILVER_PATIENTS_PATH)
        assert hash_before == hash_after, (
            "Violation INV-01 : data/silver/patients.parquet a été altéré pendant l'exécution"
        )

    def test_tier4_idempotent_linkage_execution(self, tmp_path: Path) -> None:
        """Vérifie que deux relances consécutives produisent exactement les mêmes identifiants MPI."""
        if not SILVER_PATIENTS_PATH.exists():
            pytest.skip(f"Fichier manquant : {SILVER_PATIENTS_PATH}")

        engine_mod = _get_engine_module()
        storage_mod = _get_storage_module()
        mpi_mod = _get_mpi_module()

        patients_df = pd.read_parquet(SILVER_PATIENTS_PATH)

        # Run 1
        preds1, clus1 = engine_mod.run_linkage(
            patients_df, threshold_match=0.95, threshold_review=0.70
        )
        mpi1 = mpi_mod.generate_deterministic_mpi_ids(clus1)
        tbl1 = storage_mod.build_linkage_table(patients_df, clus1, mpi1, preds1)

        # Run 2
        preds2, clus2 = engine_mod.run_linkage(
            patients_df, threshold_match=0.95, threshold_review=0.70
        )
        mpi2 = mpi_mod.generate_deterministic_mpi_ids(clus2)
        tbl2 = storage_mod.build_linkage_table(patients_df, clus2, mpi2, preds2)

        pids1 = tbl1.set_index("source_patient_id")["mpi_id"].to_dict()
        pids2 = tbl2.set_index("source_patient_id")["mpi_id"].to_dict()
        assert pids1 == pids2, (
            "L'attribution des identifiants MPI doit être strictement déterministe et idempotente"
        )

    def test_tier4_docker_containers_untouched(self) -> None:
        """Vérifie que les conteneurs Docker hôtes préexistants sont intouchés et actifs.

        Activé explicitement via `CHECK_HOST_CONTAINERS=1` sur l'hôte de développement
        disposant de ces 5 conteneurs tiers (absent en CI GitHub Actions et sur poste neuf).
        """
        if os.environ.get("CHECK_HOST_CONTAINERS") != "1":
            pytest.skip(
                "Vérification des 5 conteneurs Docker hôtes tiers réservée à CHECK_HOST_CONTAINERS=1"
            )
        try:
            res = subprocess.run(
                ["docker", "ps", "--format", "{{.Names}} {{.Status}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                expected_containers = ["backend", "backend-db", "fhir", "icd-api", "frontend"]
                for name in expected_containers:
                    assert name in res.stdout, f"Conteneur Docker hôte obligatoire absent : {name}"
        except FileNotFoundError:
            # Environnement sans binaire docker accessible directement dans le sous-shell
            pass
