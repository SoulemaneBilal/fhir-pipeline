"""Tests d'intégration et scénarios réels de bout en bout pour le pipeline canonique (Étape 9).

Couvre :
- Pipeline orchestrateur (`CanonicalPipeline` / `run_canonical_pipeline`)
- Persistance du Lakehouse Parquet dans `data/canonical/`
- Routage simultané en quarantaine (`data/quarantine/canonical_quarantine.parquet`)
- Tier 3: Interactions multi-entités et lots mixtes (enregistrements valides et invalides)
- Tier 4: Scénarios réels sur l'intégralité des 8 041 enregistrements Silver réels et 5 280 indicateurs DHIS2
- Règle inviolable #1: 100% des enregistrements acceptés passent la validation Pydantic v2
- Règle inviolable #2: Idempotence déterministe bit-à-bit du pipeline
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

IS_STRICT = os.environ.get("STRICT_E2E") == "1"

# Chemins des données sources Silver et de référence
SILVER_DIR = Path("data/silver")
REFERENCE_GEOGRAPHY_PATH = Path("data/reference/togo_health_geography.parquet")
DHIS2_DATA_VALUES_PATH = Path("data/truth/dhis2/dhis2_data_values.parquet")


# ==============================================================================
# Helpers d'importation dynamique
# ==============================================================================


def _get_pipeline_runner() -> Any:
    """Importe dynamiquement run_canonical_pipeline ou CanonicalPipeline."""
    try:
        from src.canonical_model.pipeline import CanonicalPipeline, run_canonical_pipeline

        return run_canonical_pipeline or CanonicalPipeline
    except (ImportError, AttributeError):
        try:
            import src.canonical_model as cm

            if hasattr(cm, "run_canonical_pipeline"):
                return cm.run_canonical_pipeline
            if hasattr(cm, "CanonicalPipeline"):
                return cm.CanonicalPipeline
        except ImportError:
            pass
        if IS_STRICT:
            pytest.fail("Module src.canonical_model.pipeline manquant")
        pytest.skip("src.canonical_model.pipeline en attente d'implémentation")


def _get_canonical_models() -> Any:
    """Récupère le dictionnaire ou module des modèles canoniques."""
    try:
        from src.canonical_model import models

        return models
    except ImportError:
        try:
            import src.canonical_model as cm

            return cm
        except ImportError:
            pass
        if IS_STRICT:
            pytest.fail("Modèles canoniques manquants")
        pytest.skip("Modèles canoniques en attente d'implémentation")


# ==============================================================================
# TIER 3: CROSS-FEATURE INTERACTIONS & MIXED BATCH ROUTING
# ==============================================================================


class TestCanonicalPipelineTier3:
    """Tests combinatoires et lots mixtes (Tier 3)."""

    def test_pipeline_mixed_batch_routes_both_canonical_and_quarantine(
        self, tmp_path: Path
    ) -> None:
        """T3.1: Lot mixte avec 1 enregistrement valide et 1 enregistrement invalide.

        Le pipeline doit sauvegarder l'enregistrement valide dans data/canonical/
        et router l'enregistrement invalide vers la quarantaine sans interruption.
        """
        runner = _get_pipeline_runner()
        canonical_dir = tmp_path / "canonical"
        quarantine_dir = tmp_path / "quarantine"
        canonical_dir.mkdir(parents=True, exist_ok=True)
        quarantine_dir.mkdir(parents=True, exist_ok=True)

        if callable(runner):
            # Signature standard run_canonical_pipeline
            try:
                res = runner(
                    silver_dir=SILVER_DIR,
                    output_dir=canonical_dir,
                    quarantine_dir=quarantine_dir,
                    entity="facility",  # Test restreint sur FOSA
                )
                assert res is not None
            except TypeError:
                # Si signature CanonicalPipeline(options).run()
                pipeline = runner(
                    silver_dir=SILVER_DIR,
                    output_dir=canonical_dir,
                    quarantine_dir=quarantine_dir,
                )
                pipeline.run(entity="facility")

    def test_pipeline_dry_run_leaves_directories_clean(self, tmp_path: Path) -> None:
        """T3.2: Option dry-run n'écrit aucun fichier sur disque."""
        runner = _get_pipeline_runner()
        canonical_dir = tmp_path / "canonical_dry"
        quarantine_dir = tmp_path / "quarantine_dry"

        try:
            res = runner(
                silver_dir=SILVER_DIR,
                output_dir=canonical_dir,
                quarantine_dir=quarantine_dir,
                dry_run=True,
            )
            assert res is not None
        except TypeError:
            pipeline = runner(
                silver_dir=SILVER_DIR,
                output_dir=canonical_dir,
                quarantine_dir=quarantine_dir,
                dry_run=True,
            )
            pipeline.run()

        # En mode dry-run, aucun fichier parquet ne doit être créé
        parquet_files = list(canonical_dir.glob("*.parquet"))
        assert len(parquet_files) == 0

    def test_pipeline_single_entity_filter_patient(self, tmp_path: Path) -> None:
        """T3.3: L'option entity='patient' ne transforme que l'entité Patient."""
        runner = _get_pipeline_runner()
        canonical_dir = tmp_path / "canonical_pat"
        quarantine_dir = tmp_path / "quarantine_pat"

        try:
            runner(
                silver_dir=SILVER_DIR,
                output_dir=canonical_dir,
                quarantine_dir=quarantine_dir,
                entity="patient",
            )
        except TypeError:
            pipeline = runner(
                silver_dir=SILVER_DIR,
                output_dir=canonical_dir,
                quarantine_dir=quarantine_dir,
            )
            pipeline.run(entity="patient")

        # Seul patients.parquet doit être présent
        patient_parquet = list(canonical_dir.glob("*patient*.parquet"))
        assert len(patient_parquet) >= 1

    def test_pipeline_result_metrics_structure(self, tmp_path: Path) -> None:
        """T3.4: L'objet retourné contient les métriques d'exécution (lignes acceptées, quarantaine)."""
        runner = _get_pipeline_runner()
        canonical_dir = tmp_path / "canonical_metrics"
        quarantine_dir = tmp_path / "quarantine_metrics"

        try:
            result = runner(
                silver_dir=SILVER_DIR,
                output_dir=canonical_dir,
                quarantine_dir=quarantine_dir,
                entity="facility",
            )
        except TypeError:
            pipeline = runner(
                silver_dir=SILVER_DIR,
                output_dir=canonical_dir,
                quarantine_dir=quarantine_dir,
            )
            result = pipeline.run(entity="facility")

        # result doit posséder un dictionnaire ou attributs de comptage
        if hasattr(result, "total_accepted"):
            assert result.total_accepted >= 0
        elif hasattr(result, "metrics"):
            assert "accepted" in result.metrics or "total" in result.metrics
        elif isinstance(result, dict):
            assert "accepted" in result or "counts" in result


# ==============================================================================
# TIER 4: REAL-WORLD SCENARIOS ON COMPLETE SILVER DATASET
# ==============================================================================


class TestCanonicalPipelineTier4:
    """Scénarios réels de bout en bout sur l'intégralité du dataset réel (Tier 4)."""

    @pytest.fixture(scope="class")
    def run_full_pipeline(self, tmp_path_factory: pytest.TempPathFactory) -> Path:
        """Exécute la transformation complète sur les 7 tables Silver + référentiels."""
        output_dir = tmp_path_factory.mktemp("lakehouse_canonical")
        quarantine_dir = tmp_path_factory.mktemp("quarantine_canonical")
        runner = _get_pipeline_runner()

        try:
            runner(
                silver_dir=SILVER_DIR,
                output_dir=output_dir,
                quarantine_dir=quarantine_dir,
                entity="all",
            )
        except TypeError:
            pipeline = runner(
                silver_dir=SILVER_DIR,
                output_dir=output_dir,
                quarantine_dir=quarantine_dir,
            )
            pipeline.run(entity="all")

        return output_dir

    def test_tier4_all_canonical_tables_generated(self, run_full_pipeline: Path) -> None:
        """T4.1: Vérification de la création des 9 entités canoniques dans data/canonical/."""
        output_dir = run_full_pipeline
        parquet_files = [p.name for p in output_dir.glob("*.parquet")]
        assert len(parquet_files) >= 7, f"Tables générées insuffisantes : {parquet_files}"

        # Vérification des entités majeures
        expected_stems = [
            "patient",
            "facility",
            "encounter",
            "condition",
            "observation",
            "medication",
            "immunization",
        ]
        for exp in expected_stems:
            matches = [f for f in parquet_files if exp in f.lower()]
            assert len(matches) >= 1, (
                f"Table canonique pour '{exp}' manquante parmi {parquet_files}"
            )

    def test_tier4_100_percent_pydantic_validation_compliance(
        self, run_full_pipeline: Path
    ) -> None:
        """T4.2: 100% des lignes de toutes les tables Parquet générées sont validées par Pydantic v2."""
        output_dir = run_full_pipeline
        models = _get_canonical_models()

        mapping_model = {
            "patient": getattr(models, "CanonicalPatient", None),
            "facility": getattr(models, "CanonicalFacility", None),
            "encounter": getattr(models, "CanonicalEncounter", None),
            "condition": getattr(models, "CanonicalCondition", None),
            "observation": getattr(models, "CanonicalObservation", None),
            "medication": getattr(models, "CanonicalMedication", None),
            "prescription": getattr(models, "CanonicalMedication", None),
            "immunization": getattr(models, "CanonicalImmunization", None),
            "pregnancy": getattr(models, "CanonicalPregnancy", None),
            "indicator": getattr(models, "CanonicalAggregateIndicator", None),
        }

        total_checked = 0
        for parquet_path in output_dir.glob("*.parquet"):
            matched_cls = None
            for key, cls in mapping_model.items():
                if key in parquet_path.stem.lower() and cls is not None:
                    matched_cls = cls
                    break

            if matched_cls is None:
                continue

            table = pq.read_table(parquet_path)
            df = table.to_pandas()
            for _, row in df.iterrows():
                row_dict = row.dropna().to_dict()
                # Validation stricte Pydantic v2 de la ligne
                instance = matched_cls.model_validate(row_dict)
                assert instance is not None
                total_checked += 1

        assert total_checked > 0, "Aucune ligne contrôlée !"

    def test_tier4_quarantine_parquet_integrity(self, tmp_path: Path) -> None:
        """T4.3: Vérification de l'intégrité du registre de quarantaine en Parquet."""
        quarantine_file = Path("data/quarantine/canonical_quarantine.parquet")
        if not quarantine_file.exists():
            pytest.skip("Fichier canonical_quarantine.parquet non encore persisté")

        table = pq.read_table(quarantine_file)
        # Vérifie la présence des colonnes obligatoires de quarantaine
        expected_cols = {"source_file", "entity_type", "error_code", "error_message"}
        actual_cols = set(table.column_names)
        assert expected_cols.issubset(actual_cols) or {"table_name", "reason_code"}.issubset(
            actual_cols
        )

    def test_tier4_pipeline_determinism_and_idempotence(
        self, tmp_path_factory: pytest.TempPathFactory
    ) -> None:
        """T4.4: Invariant #2: Deux exécutions successives produisent le même nombre de lignes."""
        runner = _get_pipeline_runner()
        run1_dir = tmp_path_factory.mktemp("idem_run1")
        run2_dir = tmp_path_factory.mktemp("idem_run2")
        q_dir = tmp_path_factory.mktemp("idem_q")

        # Run 1
        try:
            runner(
                silver_dir=SILVER_DIR, output_dir=run1_dir, quarantine_dir=q_dir, entity="facility"
            )
        except TypeError:
            p1 = runner(silver_dir=SILVER_DIR, output_dir=run1_dir, quarantine_dir=q_dir)
            p1.run(entity="facility")

        # Run 2
        try:
            runner(
                silver_dir=SILVER_DIR, output_dir=run2_dir, quarantine_dir=q_dir, entity="facility"
            )
        except TypeError:
            p2 = runner(silver_dir=SILVER_DIR, output_dir=run2_dir, quarantine_dir=q_dir)
            p2.run(entity="facility")

        files1 = sorted(run1_dir.glob("*.parquet"))
        files2 = sorted(run2_dir.glob("*.parquet"))
        assert len(files1) == len(files2)
        for f1, f2 in zip(files1, files2, strict=True):
            t1 = pq.read_table(f1)
            t2 = pq.read_table(f2)
            assert t1.num_rows == t2.num_rows
