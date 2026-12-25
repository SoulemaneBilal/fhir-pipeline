"""Test de résilience sur jeu de données externe indépendant (P2, correction.md §4.1).

Ce test vérifie que le pipeline est résilient face à des données externes
qui ne proviennent PAS de src/generation/ (évite le biais de circularité).
Le jeu de données externe simule des exports réels dégradés :
- Dates hétérogènes (ISO, jour/mois/année, mois/jour/année)
- Patronymes avec espaces, majuscules, valeurs nulles
- Libellés cliniques libres ("palu simple", "Paludisme non compliqué", "PALUDISME")
- Doublons partiels et exacts
- Données agrégées DHIS2 mélangées avec données individuelles

Ces données sont générées par tests/external_data/generate_external_dataset.py
et sont totalement indépendantes du générateur de vérité terrain.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.cleaning import CleaningConfig, SilverCleaningEngine
from src.profiling import QualityProfiler

EXTERNAL_DATA_DIR = Path("tests/external_data")


def _ensure_external_dataset() -> None:
    """Génère le jeu de données externe s'il n'existe pas déjà."""
    patients_path = EXTERNAL_DATA_DIR / "patients_external.parquet"
    if not patients_path.exists():
        from tests.external_data.generate_external_dataset import (
            generate_external_degraded_dataset,
        )

        generate_external_degraded_dataset(str(EXTERNAL_DATA_DIR))


@pytest.mark.external
def test_external_dataset_resilience(tmp_path: Path) -> None:
    """FEAT-EXT-01 : Le pipeline doit traiter des données externes dégradées
    sans perte silencieuse et avec un score qualité raisonnable."""
    _ensure_external_dataset()

    # Charger le jeu externe
    patients_df = pd.read_parquet(EXTERNAL_DATA_DIR / "patients_external.parquet")
    consultations_df = pd.read_parquet(EXTERNAL_DATA_DIR / "consultations_external.parquet")
    pd.read_parquet(EXTERNAL_DATA_DIR / "dhis2_aggregates_external.parquet")  # noqa: F841 (chargement de validation uniquement)

    # Vérifier que les données externes sont bien dégradées (pas des données propres)
    assert patients_df["nom"].isnull().any(), "Données externes doivent contenir des valeurs nulles"
    assert patients_df["date_naissance"].isnull().any(), (
        "Données externes doivent contenir des dates nulles"
    )

    # Écrire dans un répertoire temporaire simulant la couche Bronze
    bronze_dir = tmp_path / "bronze"
    bronze_dir.mkdir()
    patients_df.to_parquet(bronze_dir / "patients.parquet", index=False)
    consultations_df.to_parquet(bronze_dir / "consultations.parquet", index=False)

    # --- Profilage qualité initiale (Avant) ---
    profiler = QualityProfiler()
    bronze_report = profiler.profile_directory(bronze_dir)
    bronze_score = bronze_report.overall_score

    # --- Nettoyage Silver (10 règles déclaratives) ---
    silver_dir = tmp_path / "silver"
    silver_dir.mkdir()
    quarantine_dir = tmp_path / "quarantine"
    quarantine_dir.mkdir()

    clean_cfg = CleaningConfig(rules_config_path=Path("config/cleaning_rules.yaml"))
    engine = SilverCleaningEngine(config=clean_cfg)
    summary = engine.clean_directory(
        bronze_dir=bronze_dir,
        silver_dir=silver_dir,
        quarantine_dir=quarantine_dir,
        dry_run=False,
        fixed_timestamp="2026-11-07T00:00:00Z",
    )

    # --- Profilage qualité après nettoyage (Après) ---
    silver_report = profiler.profile_directory(silver_dir)
    silver_score = silver_report.overall_score

    # --- Assertions de résilience ---
    # 1. Le score qualité doit s'améliorer (ou rester stable si déjà élevé)
    assert silver_score >= bronze_score, (
        f"Score qualité doit s'améliorer ou rester stable : {bronze_score:.1f}% -> {silver_score:.1f}%"
    )

    # 2. Aucune perte silencieuse : toutes les lignes doivent être soit nettoyées, soit en quarantaine
    total_input = len(patients_df) + len(consultations_df)
    total_output = 0
    if (silver_dir / "patients.parquet").exists():
        total_output += len(pd.read_parquet(silver_dir / "patients.parquet"))
    if (silver_dir / "consultations.parquet").exists():
        total_output += len(pd.read_parquet(silver_dir / "consultations.parquet"))
    total_quarantined = summary.quarantined_count

    assert total_output + total_quarantined >= total_input, (
        f"Perte silencieuse détectée : {total_input} entrées en entrée, "
        f"{total_output} en sortie + {total_quarantined} en quarantaine"
    )

    # 3. Le nettoyage doit avoir effectué au moins une modification sur des données dégradées
    assert summary.modifications_count > 0, (
        "Le nettoyage doit effectuer au moins une modification sur des données dégradées externes"
    )

    # 4. Le score après nettoyage doit être >= 70% (seuil minimal acceptable)
    assert silver_score >= 70.0, (
        f"Score qualité après nettoyage trop faible : {silver_score:.1f}% (seuil minimal 70%)"
    )


@pytest.mark.external
def test_external_dataset_no_silent_loss(tmp_path: Path) -> None:
    """FEAT-EXT-02 : Zéro perte silencieuse sur données externes - tout rejet est tracé."""
    _ensure_external_dataset()

    patients_df = pd.read_parquet(EXTERNAL_DATA_DIR / "patients_external.parquet")
    bronze_dir = tmp_path / "bronze"
    bronze_dir.mkdir()
    patients_df.to_parquet(bronze_dir / "patients.parquet", index=False)

    silver_dir = tmp_path / "silver"
    quarantine_dir = tmp_path / "quarantine"

    clean_cfg = CleaningConfig(rules_config_path=Path("config/cleaning_rules.yaml"))
    engine = SilverCleaningEngine(config=clean_cfg)
    summary = engine.clean_directory(
        bronze_dir=bronze_dir,
        silver_dir=silver_dir,
        quarantine_dir=quarantine_dir,
        dry_run=False,
        fixed_timestamp="2026-11-07T00:00:00Z",
    )

    # Nombre de lignes en entrée
    total_input = len(patients_df)

    # Nombre de lignes en sortie Silver
    silver_patients = silver_dir / "patients.parquet"
    total_output = len(pd.read_parquet(silver_patients)) if silver_patients.exists() else 0

    # Tout doit être comptabilisé : sortie + quarantaine = entrée
    assert total_output + summary.quarantined_count == total_input, (
        f"Perte silencieuse : {total_input} en entrée, "
        f"{total_output} en sortie + {summary.quarantined_count} en quarantaine"
    )

    # Le journal d'audit doit tracer les modifications
    audit_log = silver_dir / "cleaning_audit_log.parquet"
    if audit_log.exists():
        audit_df = pd.read_parquet(audit_log)
        assert len(audit_df) > 0, (
            "Le journal d'audit doit contenir des entrées sur données dégradées"
        )
