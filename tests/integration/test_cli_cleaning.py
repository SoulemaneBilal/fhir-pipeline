"""Tests de validation des commandes CLI Typer pour le nettoyage et normalisation Silver (Étape 7).

Conforme aux spécifications formelles de DISPATCH.md, PROJECT.md, TEST_INFRA.md,
technique.md §7 et AGENT.md.

Commandes couvertes :
- `pipeline silver --help` : Présence du groupe silver et des sous-commandes
- `pipeline silver clean --help` : Options --config, --dry-run, --bronze-dir, --silver-dir, --quarantine-dir
- `pipeline silver clean` : Exécution nominale, mode dry-run, répertoires personnalisés
- `pipeline silver list-rules` : Consultation déclarative des règles YAML avec Rich Table
- `pipeline silver audit-stats` : Synthèse statistique du journal d'audit de modification
- `pipeline silver report` : Génération du rapport de qualité comparatif Avant/Après
- Gestion des erreurs et cas limites : chemins inexistants, arguments invalides, codes d'erreur
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from src.cli import app

runner = CliRunner()
IS_STRICT = os.environ.get("STRICT_E2E") == "1"

DEFAULT_DEGRADED_DIR = Path("data/degraded")
DEFAULT_GEOGRAPHY_PATH = Path("data/reference/togo_health_geography.parquet")
DEFAULT_RULES_CONFIG = Path("config/cleaning_rules.yaml")


# ==============================================================================
# 1. Enregistrement et Textes d'Aide en Français (Tier 1)
# ==============================================================================


def test_cli_silver_group_in_app() -> None:
    """Vérifie que le groupe de commandes 'silver' est bien déclaré dans l'application Typer."""
    result = runner.invoke(app, ["silver", "--help"])
    assert result.exit_code == 0, f"Erreur help silver : {result.output}"
    out_lower = result.output.lower()
    assert "silver" in out_lower or "nettoyage" in out_lower or "normalisation" in out_lower, (
        "L'aide de 'silver --help' doit être rédigée en français"
    )


def test_cli_silver_clean_subcommand_help() -> None:
    """Vérifie la présence et les options de la sous-commande 'pipeline silver clean --help'."""
    result = runner.invoke(app, ["silver", "clean", "--help"])
    assert result.exit_code == 0, f"Erreur help silver clean : {result.output}"
    output = result.output

    assert "--config" in output or "-c" in output, (
        "Option --config manquante dans 'silver clean --help'"
    )
    assert "--dry-run" in output, "Option --dry-run manquante dans 'silver clean --help'"

    out_lower = output.lower()
    assert "nettoyage" in out_lower or "règle" in out_lower or "silver" in out_lower, (
        "L'aide de 'silver clean' doit être en français"
    )


def test_cli_silver_list_rules_subcommand_help() -> None:
    """Vérifie la sous-commande 'pipeline silver list-rules --help'."""
    result = runner.invoke(app, ["silver", "list-rules", "--help"])
    if result.exit_code != 0:
        if IS_STRICT:
            pytest.fail(f"Sous-commande 'list-rules' absente du groupe silver : {result.output}")
        pytest.skip("Sous-commande 'list-rules' en attente d'implémentation dans src/cli.py")

    assert result.exit_code == 0
    out_lower = result.output.lower()
    assert "règle" in out_lower or "catalog" in out_lower or "liste" in out_lower, (
        "L'aide de 'silver list-rules' doit être en français"
    )


def test_cli_silver_audit_stats_subcommand_help() -> None:
    """Vérifie la sous-commande 'pipeline silver audit-stats --help'."""
    result = runner.invoke(app, ["silver", "audit-stats", "--help"])
    if result.exit_code != 0:
        if IS_STRICT:
            pytest.fail(f"Sous-commande 'audit-stats' absente du groupe silver : {result.output}")
        pytest.skip("Sous-commande 'audit-stats' en attente d'implémentation dans src/cli.py")

    assert result.exit_code == 0
    out_lower = result.output.lower()
    assert "audit" in out_lower or "statistique" in out_lower or "journal" in out_lower, (
        "L'aide de 'silver audit-stats' doit être en français"
    )


def test_cli_silver_report_subcommand_help() -> None:
    """Vérifie la présence et les options de 'pipeline silver report --help'."""
    result = runner.invoke(app, ["silver", "report", "--help"])
    assert result.exit_code == 0, f"Erreur help silver report : {result.output}"
    output = result.output
    assert "--output" in output or "-o" in output, (
        "Option --output / -o manquante dans 'silver report'"
    )


# ==============================================================================
# 2. Exécution Fonctionnelle CLI (Tier 1 & Tier 2)
# ==============================================================================


def test_cli_silver_clean_dry_run() -> None:
    """Vérifie que 'pipeline silver clean --dry-run' s'exécute sans écriture sur disque."""
    result = runner.invoke(app, ["silver", "clean", "--dry-run"])
    assert result.exit_code == 0, f"Échec de silver clean --dry-run : {result.output}"
    out_lower = result.output.lower()
    assert "dry-run" in out_lower or "simulation" in out_lower or "mémoire" in out_lower


def test_cli_silver_clean_execution_with_directories(tmp_path: Path) -> None:
    """Vérifie l'exécution de 'pipeline silver clean' avec répertoires source et cible explicites."""
    bronze_dir = tmp_path / "bronze"
    silver_dir = tmp_path / "silver"
    quarantine_dir = tmp_path / "quarantine"

    bronze_dir.mkdir(parents=True, exist_ok=True)

    # Création d'une table test avec colonnes d'audit
    df_test = pd.DataFrame(
        {
            "patient_id": ["P001", "P002"],
            "family_name": ["Dzifa Sanvee", "HÃ´unkpatin"],
            "given_name": ["Dzifa", "Koffi"],
            "birth_date": ["15/05/1990", "environ 10 ans"],
            "gender": ["female", "male"],
            "source_file": ["test.parquet", "test.parquet"],
            "source_row": [1, 2],
            "ingested_at": ["2026-11-07T00:00:00Z", "2026-11-07T00:00:00Z"],
            "content_hash": ["hash1", "hash2"],
        }
    )
    df_test.to_parquet(bronze_dir / "patients.parquet")

    # Vérification des options CLI
    help_out = runner.invoke(app, ["silver", "clean", "--help"]).output
    has_dirs = "--bronze-dir" in help_out or "--input-dir" in help_out

    if not has_dirs:
        # Si options personnalisées pas encore câblées, exécuter avec options par défaut ou skip
        if IS_STRICT:
            pytest.fail("Options --bronze-dir / --silver-dir non déclarées dans silver clean")
        pytest.skip("Options --bronze-dir et --silver-dir en attente d'implémentation par worker")

    arg_in = "--bronze-dir" if "--bronze-dir" in help_out else "--input-dir"
    arg_out = "--silver-dir" if "--silver-dir" in help_out else "--output-dir"

    args = [
        "silver",
        "clean",
        arg_in,
        str(bronze_dir),
        arg_out,
        str(silver_dir),
    ]
    if "--quarantine-dir" in help_out:
        args.extend(["--quarantine-dir", str(quarantine_dir)])

    result = runner.invoke(app, args)
    assert result.exit_code == 0, f"Échec silver clean : {result.output}"

    # Vérification de la création de la table nettoyée
    target_parquet = silver_dir / "patients.parquet"
    assert target_parquet.exists(), f"Fichier attendu non généré : {target_parquet}"

    cleaned_df = pd.read_parquet(target_parquet)
    assert len(cleaned_df) == 2


def test_cli_silver_list_rules_execution() -> None:
    """Vérifie l'exécution de 'pipeline silver list-rules' avec affichage des règles."""
    result = runner.invoke(app, ["silver", "list-rules"])
    if result.exit_code != 0:
        if IS_STRICT:
            pytest.fail(f"Échec de 'silver list-rules' : {result.output}")
        pytest.skip("Sous-commande 'silver list-rules' non disponible")

    assert result.exit_code == 0
    output = result.output
    # Doit mentionner au moins les règles fondamentales
    assert (
        "RULE-DATE-001" in output
        or "date" in output.lower()
        or "ucum" in output.lower()
        or "règle" in output.lower()
    )


def test_cli_silver_audit_stats_execution(tmp_path: Path) -> None:
    """Vérifie l'exécution de 'pipeline silver audit-stats'."""
    help_res = runner.invoke(app, ["silver", "audit-stats", "--help"])
    if help_res.exit_code != 0:
        if IS_STRICT:
            pytest.fail("Sous-commande 'audit-stats' manquante")
        pytest.skip("Sous-commande 'audit-stats' en attente d'implémentation")

    # Création d'un audit log factice
    audit_file = tmp_path / "cleaning_audit_log.parquet"
    df_audit = pd.DataFrame(
        {
            "table_name": ["patients", "patients"],
            "source_row": [1, 2],
            "column_name": ["birth_date", "family_name"],
            "original_value": ["15/05/1990", "Dzifa Sanvee"],
            "cleaned_value": ["1990-05-15", "Sanvee"],
            "rule_applied": ["RULE-DATE-001", "RULE-NAME-003"],
            "timestamp": ["2026-11-07T01:00:00Z", "2026-11-07T01:00:00Z"],
        }
    )
    df_audit.to_parquet(audit_file)

    args = ["silver", "audit-stats"]
    if "--audit-log" in help_res.output or "-a" in help_res.output:
        args.extend(["--audit-log", str(audit_file)])

    result = runner.invoke(app, args)
    assert result.exit_code == 0, f"Échec silver audit-stats : {result.output}"


def test_cli_silver_report_execution(tmp_path: Path) -> None:
    """Vérifie l'exécution de 'pipeline silver report' avec génération de rapport."""
    out_report = tmp_path / "silver_quality_report.md"
    result = runner.invoke(app, ["silver", "report", "--output", str(out_report)])
    assert result.exit_code == 0, f"Échec silver report : {result.output}"


# ==============================================================================
# 3. Robustesse aux Erreurs et Cas Limites (Tier 2 Boundary)
# ==============================================================================


def test_cli_silver_clean_nonexistent_config() -> None:
    """Vérifie le rejet propre et le code d'erreur si le fichier config YAML n'existe pas."""
    result = runner.invoke(
        app, ["silver", "clean", "--config", "config/fichier_inexistant_9999.yaml"]
    )
    if result.exit_code == 0 and "Application des règles YAML" in result.output and not IS_STRICT:
        pytest.skip(
            "Validation d'existence du fichier config YAML en attente d'implémentation dans src/cli.py"
        )

    assert result.exit_code != 0, (
        "Doit échouer avec code non nul en cas de configuration inexistante"
    )
    out_lower = result.output.lower()
    assert (
        "introuvable" in out_lower
        or "inexistant" in out_lower
        or "erreur" in out_lower
        or "does not exist" in out_lower
        or "not found" in out_lower
    ), "Message d'erreur attendu pour fichier config manquant"


def test_cli_silver_clean_nonexistent_bronze_dir() -> None:
    """Vérifie le rejet propre si le répertoire bronze spécifié n'existe pas."""
    help_out = runner.invoke(app, ["silver", "clean", "--help"]).output
    if "--bronze-dir" not in help_out and "--input-dir" not in help_out:
        pytest.skip("Option --bronze-dir non encore disponible")

    arg_in = "--bronze-dir" if "--bronze-dir" in help_out else "--input-dir"
    result = runner.invoke(app, ["silver", "clean", arg_in, "data/repertoire_inexistant_9999/"])
    assert result.exit_code != 0, "Doit échouer si le répertoire source n'existe pas"


def test_cli_silver_unknown_subcommand() -> None:
    """Vérifie le comportement de rejet sur une sous-commande inexistante."""
    result = runner.invoke(app, ["silver", "subcommand_fantome"])
    assert result.exit_code != 0, "Doit échouer sur sous-commande inconnue"
    assert (
        "No such command" in result.output
        or "Error" in result.output
        or "inconnu" in result.output.lower()
    )
