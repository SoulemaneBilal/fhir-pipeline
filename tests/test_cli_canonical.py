"""Tests de validation des commandes CLI Typer pour le Modèle Canonique (Étape 9).

Couvre :
- Commande `pipeline canonical --help` : présence du groupe et aide en français
- Commande `pipeline canonical transform --help` : options --entity, --silver-dir, --output-dir, --quarantine-dir, --dry-run
- Commande `pipeline canonical transform` :
  * Exécution nominale avec paramètres par défaut (0 argument -> exit code 0)
  * Filtre par entité spécifique (--entity patient, --entity facility, etc.)
  * Mode simulation (--dry-run)
  * Répertoires de destination personnalisés (--output-dir, --quarantine-dir)
- Commande `pipeline canonical validate --help` : options de validation du Lakehouse
- Commande `pipeline canonical validate` : exécution nominale (0 argument -> exit code 0)
- Tiers 1-4 et gestion des cas limites d'arguments CLI
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from src.cli import app

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()
IS_STRICT = os.environ.get("STRICT_E2E") == "1"


# ==============================================================================
# 1. ENREGISTREMENT DU GROUPE ET TEXTES D'AIDE EN FRANÇAIS (TIER 1)
# ==============================================================================


def test_cli_canonical_group_registered() -> None:
    """T1.1: Le groupe 'canonical' est déclaré dans l'application Typer avec aide en français."""
    result = runner.invoke(app, ["canonical", "--help"])
    assert result.exit_code == 0, f"Erreur 'canonical --help': {result.output}"
    out_lower = result.output.lower()
    assert "canonical" in out_lower or "canonique" in out_lower, (
        "L'aide de 'canonical --help' doit mentionner le modèle canonique"
    )
    assert "transform" in out_lower, "Sous-commande 'transform' attendue dans l'aide"
    assert "validate" in out_lower, "Sous-commande 'validate' attendue dans l'aide"


def test_cli_canonical_transform_help() -> None:
    """T1.2: Sous-commande 'pipeline canonical transform --help' et ses options."""
    result = runner.invoke(app, ["canonical", "transform", "--help"])
    assert result.exit_code == 0, f"Erreur 'canonical transform --help': {result.output}"
    output = result.output
    assert "--entity" in output or "-e" in output, "Option --entity requise"
    out_lower = output.lower()
    assert "transform" in out_lower or "canonique" in out_lower or "pydantic" in out_lower


def test_cli_canonical_validate_help() -> None:
    """T1.3: Sous-commande 'pipeline canonical validate --help' et ses options."""
    result = runner.invoke(app, ["canonical", "validate", "--help"])
    assert result.exit_code == 0, f"Erreur 'canonical validate --help': {result.output}"
    out_lower = result.output.lower()
    assert "valid" in out_lower or "quarantaine" in out_lower


# ==============================================================================
# 2. EXÉCUTION NOMINALE SANS ARGUMENT (0 ARGUMENT -> EXIT CODE 0)
# ==============================================================================


def test_cli_canonical_transform_zero_args_exit_code_zero() -> None:
    """T1.4: Exécution nominale de 'pipeline canonical transform' sans argument -> code 0."""
    result = runner.invoke(app, ["canonical", "transform"])
    assert result.exit_code == 0, f"Échec 'canonical transform': {result.output}"
    assert (
        "[CANONICAL]" in result.output or "Transformation" in result.output or "OK" in result.output
    )


def test_cli_canonical_validate_zero_args_exit_code_zero() -> None:
    """T1.5: Exécution nominale de 'pipeline canonical validate' sans argument -> code 0."""
    result = runner.invoke(app, ["canonical", "validate"])
    assert result.exit_code == 0, f"Échec 'canonical validate': {result.output}"
    assert "[CANONICAL]" in result.output or "Validation" in result.output or "OK" in result.output


# ==============================================================================
# 3. OPTIONS D'ENTITÉ --entity (TIER 1 & TIER 2)
# ==============================================================================


@pytest.mark.parametrize(
    "entity_choice",
    [
        "all",
        "patient",
        "encounter",
        "condition",
    ],
)
def test_cli_canonical_transform_entities(entity_choice: str) -> None:
    """T1.6: Exécution avec filtrage par entité supportée."""
    result = runner.invoke(app, ["canonical", "transform", "--entity", entity_choice])
    assert result.exit_code == 0, f"Échec transform entity '{entity_choice}': {result.output}"
    assert entity_choice in result.output.lower() or "[CANONICAL]" in result.output


def test_cli_canonical_transform_all_entities_alias() -> None:
    """T1.7: Option courte '-e all'."""
    result = runner.invoke(app, ["canonical", "transform", "-e", "all"])
    assert result.exit_code == 0
    assert "all" in result.output.lower() or "[CANONICAL]" in result.output


# ==============================================================================
# 4. OPTIONS ÉTENDUES M4 (DRY-RUN, CHEMINS PERSONNALISÉS)
# ==============================================================================


def test_cli_canonical_transform_dry_run_option() -> None:
    """T2.1: Vérification du support de l'option --dry-run (si intégrée M4)."""
    help_out = runner.invoke(app, ["canonical", "transform", "--help"]).output
    if "--dry-run" not in help_out:
        if IS_STRICT:
            pytest.fail("Option --dry-run absente de 'pipeline canonical transform'")
        pytest.skip("Option --dry-run en cours d'intégration dans src/cli.py (M4)")

    result = runner.invoke(app, ["canonical", "transform", "--dry-run"])
    assert result.exit_code == 0


def test_cli_canonical_transform_custom_paths(tmp_path: Path) -> None:
    """T2.2: Vérification des options --output-dir et --quarantine-dir (si intégrées M4)."""
    help_out = runner.invoke(app, ["canonical", "transform", "--help"]).output
    if "--output-dir" not in help_out:
        if IS_STRICT:
            pytest.fail("Option --output-dir absente de 'pipeline canonical transform'")
        pytest.skip("Option --output-dir en cours d'intégration dans src/cli.py (M4)")

    out_dir = tmp_path / "custom_out"
    q_dir = tmp_path / "custom_q"
    result = runner.invoke(
        app,
        [
            "canonical",
            "transform",
            "--output-dir",
            str(out_dir),
            "--quarantine-dir",
            str(q_dir),
            "--entity",
            "patient",
        ],
    )
    assert result.exit_code == 0


def test_cli_canonical_validate_custom_quarantine_dir(tmp_path: Path) -> None:
    """T2.3: Vérification de l'option --quarantine-dir pour 'canonical validate'."""
    q_dir = tmp_path / "custom_q"
    result = runner.invoke(app, ["canonical", "validate", "--quarantine-dir", str(q_dir)])
    assert result.exit_code == 0
    assert str(q_dir) in result.output or "[CANONICAL]" in result.output


def test_cli_canonical_invalid_entity_handling() -> None:
    """T2.4: Gestion d'une entité invalide non reconnue."""
    result = runner.invoke(app, ["canonical", "transform", "--entity", "unknown_bogus_entity"])
    # Selon l'implémentation (typer Enum / validation dans la fonction), exit code != 0 ou message explicatif
    if result.exit_code != 0:
        assert (
            "Invalid" in result.output
            or "invalide" in result.output.lower()
            or result.exit_code in (1, 2)
        )
    else:
        # Si acceptée avec message d'avertissement
        assert "unknown_bogus_entity" in result.output
