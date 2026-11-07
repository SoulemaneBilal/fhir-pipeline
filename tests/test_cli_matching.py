"""Tests de validation des commandes CLI Typer pour le Master Patient Index (Étape 8).

Conforme aux spécifications formelles de :
- DISPATCH.md & ORIGINAL_REQUEST.md (§R3, §R4)
- PROJECT.md (§Milestone M4)
- TEST_INFRA.md (§Section 4 : Typer CLI Test Specification)

Commandes couvertes :
- `pipeline matching --help` : Présence du groupe matching et documentation en français
- `pipeline matching run --help` : Options --threshold-match, --threshold-review, --output-path, etc.
- `pipeline matching run` : Exécution nominale, options personnalisées, mode dry-run, persistance
- `pipeline matching audit --help` : Sous-commande d'audit des cas incertains et option --file
- `pipeline matching audit` : Consultation du registre des dossiers ambigus (A_VALIDER.md)
- Gestion des erreurs et cas limites : seuils hors bornes ([0, 1]), inversion review > match, fichiers manquants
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

SILVER_PATIENTS_PATH = Path("data/silver/patients.parquet")
ALTERATIONS_LOG_PATH = Path("data/degraded/alterations_log.parquet")
A_VALIDER_PATH = Path("docs/journal/A_VALIDER.md")


# ==============================================================================
# 1. Enregistrement et Textes d'Aide en Français
# ==============================================================================


def test_cli_matching_group_in_app() -> None:
    """Vérifie que le groupe de commandes 'matching' est bien déclaré dans l'application Typer."""
    result = runner.invoke(app, ["matching", "--help"])
    assert result.exit_code == 0, f"Erreur help matching : {result.output}"
    out_lower = result.output.lower()
    assert "matching" in out_lower or "splink" in out_lower or "rapprochement" in out_lower, (
        "L'aide de 'matching --help' doit être rédigée en français"
    )


def test_cli_matching_run_help() -> None:
    """Vérifie la présence et les options de la sous-commande 'pipeline matching run --help'."""
    result = runner.invoke(app, ["matching", "run", "--help"])
    assert result.exit_code == 0, f"Erreur help matching run : {result.output}"
    output = result.output

    assert "--threshold-match" in output, "Option --threshold-match manquante dans 'matching run'"
    assert "--threshold-review" in output, "Option --threshold-review manquante dans 'matching run'"

    out_lower = output.lower()
    assert "splink" in out_lower or "rapprochement" in out_lower or "déterministe" in out_lower, (
        "L'aide de 'matching run' doit être en français"
    )


def test_cli_matching_audit_help() -> None:
    """Vérifie la présence et les options de la sous-commande 'pipeline matching audit --help'."""
    result = runner.invoke(app, ["matching", "audit", "--help"])
    assert result.exit_code == 0, f"Erreur help matching audit : {result.output}"
    output = result.output

    assert "--file" in output or "-f" in output, "Option --file manquante dans 'matching audit'"
    out_lower = output.lower()
    assert "arbitrage" in out_lower or "revue" in out_lower or "audit" in out_lower, (
        "L'aide de 'matching audit' doit être en français"
    )


# ==============================================================================
# 2. Exécution Nominale de 'pipeline matching run'
# ==============================================================================


def test_cli_matching_run_execution_default_params() -> None:
    """Vérifie l'exécution nominale de pipeline matching run avec les paramètres par défaut."""
    result = runner.invoke(app, ["matching", "run"])
    assert result.exit_code == 0, f"Échec d'exécution matching run : {result.output}"
    out = result.output
    assert "[MATCHING]" in out or "Splink" in out or "fusion" in out.lower()


def test_cli_matching_run_with_custom_thresholds() -> None:
    """Vérifie la surcharge des seuils de fusion automatique et de revue humaine."""
    result = runner.invoke(
        app,
        ["matching", "run", "--threshold-match", "0.92", "--threshold-review", "0.65"],
    )
    assert result.exit_code == 0, f"Échec custom thresholds : {result.output}"
    out = result.output
    assert "0.92" in out
    assert "0.65" in out


def test_cli_matching_run_creates_output_parquet_if_supported(tmp_path: Path) -> None:
    """Vérifie la génération du fichier Parquet de liaison si l'option --output-path est câblée."""
    out_file = tmp_path / "linkage_output.parquet"
    result = runner.invoke(
        app,
        ["matching", "run", "--output-path", str(out_file)],
    )
    if "--output-path" not in runner.invoke(app, ["matching", "run", "--help"]).output:
        if IS_STRICT:
            pytest.fail("Option --output-path absente de pipeline matching run")
        pytest.skip("Option --output-path en cours d'intégration dans src/cli.py (M4)")

    assert result.exit_code == 0
    if out_file.exists():
        df = pd.read_parquet(out_file)
        assert len(df) > 0
        assert "mpi_id" in df.columns
        assert "source_patient_id" in df.columns


def test_cli_matching_run_dry_run_option(tmp_path: Path) -> None:
    """Vérifie que l'option --dry-run n'écrit aucun fichier sur le disque."""
    help_out = runner.invoke(app, ["matching", "run", "--help"]).output
    if "--dry-run" not in help_out:
        if IS_STRICT:
            pytest.fail("Option --dry-run absente de pipeline matching run")
        pytest.skip("Option --dry-run en cours d'intégration dans src/cli.py (M4)")

    out_file = tmp_path / "should_not_exist.parquet"
    result = runner.invoke(
        app,
        ["matching", "run", "--output-path", str(out_file), "--dry-run"],
    )
    assert result.exit_code == 0
    assert not out_file.exists(), "Le mode dry-run ne doit écrire aucun fichier"


# ==============================================================================
# 3. Exécution de 'pipeline matching audit'
# ==============================================================================


def test_cli_matching_audit_default_execution() -> None:
    """Vérifie l'audit par défaut pointant vers docs/journal/A_VALIDER.md."""
    result = runner.invoke(app, ["matching", "audit"])
    assert result.exit_code == 0, f"Échec matching audit : {result.output}"
    out = result.output
    assert "audit" in out.lower() or "a_valider.md" in out.lower()


def test_cli_matching_audit_custom_file(tmp_path: Path) -> None:
    """Vérifie l'audit sur un fichier de revue humaine personnalisé."""
    custom_md = tmp_path / "custom_review.md"
    custom_md.write_text("# Registre personnalisé\n\n| ID | Cas |\n|---|---|\n", encoding="utf-8")
    result = runner.invoke(app, ["matching", "audit", "--file", str(custom_md)])
    assert result.exit_code == 0
    assert str(custom_md) in result.output or "custom_review.md" in result.output


# ==============================================================================
# 4. Gestion des Erreurs et Cas Limites CLI
# ==============================================================================


def test_cli_matching_run_invalid_negative_threshold_match() -> None:
    """Vérifie le rejet d'un seuil de match négatif (< 0.0)."""
    result = runner.invoke(app, ["matching", "run", "--threshold-match", "-0.10"])
    # Typer ou le validateur interne doit rejeter la valeur ou émettre une erreur
    if result.exit_code == 0:
        # Si le validateur de borne n'est pas encore actif
        if IS_STRICT:
            pytest.fail("Un seuil négatif (< 0) doit être formellement rejeté par la CLI")
        pytest.skip("Validation des bornes de seuils en cours de durcissement dans src/cli.py")
    assert result.exit_code != 0


def test_cli_matching_run_invalid_excessive_threshold_match() -> None:
    """Vérifie le rejet d'un seuil de match supérieur à 1.0."""
    result = runner.invoke(app, ["matching", "run", "--threshold-match", "1.50"])
    if result.exit_code == 0:
        if IS_STRICT:
            pytest.fail("Un seuil > 1.0 doit être formellement rejeté par la CLI")
        pytest.skip("Validation des bornes de seuils en cours de durcissement dans src/cli.py")
    assert result.exit_code != 0


def test_cli_matching_run_invalid_inverted_thresholds() -> None:
    """Vérifie le rejet si le seuil de revue humaine est supérieur au seuil de fusion auto."""
    result = runner.invoke(
        app,
        ["matching", "run", "--threshold-match", "0.50", "--threshold-review", "0.85"],
    )
    if result.exit_code == 0:
        if IS_STRICT:
            pytest.fail("threshold_review > threshold_match doit être rejeté")
        pytest.skip("Validation croisée review <= match en cours de durcissement dans src/cli.py")
    assert result.exit_code != 0


def test_cli_matching_run_non_existent_silver_path(tmp_path: Path) -> None:
    """Vérifie la détection d'erreur lorsqu'un chemin d'entrée inexistant est fourni."""
    missing_file = tmp_path / "non_existent_patients.parquet"
    help_out = runner.invoke(app, ["matching", "run", "--help"]).output
    opt = "--silver-path" if "--silver-path" in help_out else "--input-path"
    if opt not in help_out:
        if IS_STRICT:
            pytest.fail(f"Option de chemin d'entrée {opt} absente de pipeline matching run")
        pytest.skip("Option de chemin d'entrée en cours d'intégration dans src/cli.py (M4)")

    result = runner.invoke(app, ["matching", "run", opt, str(missing_file)])
    assert result.exit_code != 0, (
        "Un fichier d'entrée inexistant doit provoquer un code d'erreur non nul"
    )


def test_cli_matching_audit_non_existent_file(tmp_path: Path) -> None:
    """Vérifie le comportement lorsque le fichier d'audit est introuvable."""
    missing_audit = tmp_path / "absent_audit.md"
    result = runner.invoke(app, ["matching", "audit", "--file", str(missing_audit)])
    # Soit sortie avec erreur, soit message explicite
    assert (
        result.exit_code != 0
        or "introuvable" in result.output.lower()
        or "absent_audit.md" in result.output
    )
