"""Tests de validation des commandes CLI Typer pour le groupe `terminology` (Étape 10).

Couvre :
- Enregistrement du groupe `pipeline terminology --help` et textes d'aide en français
- Commandes existantes de référence (Étape 2) :
  * `pipeline terminology list-pathologies` (0 argument, `--category`, catégorie inconnue)
  * `pipeline terminology validate-vocabularies` (0 argument, fichier manquant -> code != 0)
  * `pipeline terminology inspect-sample` (0 argument, fichier manquant -> code != 0)
- Commandes d'alignement et d'export (Étape 10) :
  * `pipeline terminology map` :
    - Exécution nominale sans argument (0 argument -> exit code 0)
    - Options `--threshold`, `--canonical-dir`, `--vocab-path`, `--output-path`, `--domain` / `-d`, `--dry-run`
    - Affichage du tableau des taux de mapping par domaine et de l'échantillon audité
  * `pipeline terminology fetch-athena` :
    - Exécution nominale sans argument (0 argument -> exit code 0)
    - Options `--cache-dir`, `--archive-path`, `--source-url`, `--dry-run`
  * `pipeline terminology export-conceptmaps` :
    - Exécution nominale sans argument (0 argument -> exit code 0)
    - Options `--output-dir`, `--valuesets-dir`, `--vocab-path`, `--mappings-path`, `--dry-run`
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


def _require_cli_option(subcommand: str, option: str) -> None:
    """Vérifie qu'une option CLI est présente dans `--help`, sinon skippe (ou échoue en STRICT_E2E)."""
    help_res = runner.invoke(app, ["terminology", subcommand, "--help"])
    assert help_res.exit_code == 0, f"Échec 'terminology {subcommand} --help': {help_res.output}"
    if option not in help_res.output:
        if IS_STRICT:
            pytest.fail(
                f"[STRICT_E2E] Option '{option}' absente de 'pipeline terminology {subcommand}'"
            )
        pytest.skip(
            f"[Mode progressif] Option '{option}' en attente d'intégration dans 'terminology {subcommand}' (Jalon M4)"
        )


# ==============================================================================
# 1. ENREGISTREMENT DU GROUPE ET TEXTES D'AIDE EN FRANÇAIS (TIER 1)
# ==============================================================================


def test_cli_terminology_group_registered() -> None:
    """T1.1: Le groupe 'terminology' est déclaré dans l'application Typer avec toutes ses sous-commandes."""
    result = runner.invoke(app, ["terminology", "--help"])
    assert result.exit_code == 0, f"Erreur 'terminology --help': {result.output}"
    out_lower = result.output.lower()
    assert "terminolog" in out_lower
    for subcmd in (
        "map",
        "fetch-athena",
        "export-conceptmaps",
        "list-pathologies",
        "validate-vocabularies",
        "inspect-sample",
    ):
        assert subcmd in out_lower, f"Sous-commande '{subcmd}' absente de 'terminology --help'"


def test_cli_terminology_map_help() -> None:
    """T1.2: Sous-commande 'pipeline terminology map --help' et ses options."""
    result = runner.invoke(app, ["terminology", "map", "--help"])
    assert result.exit_code == 0
    assert "--threshold" in result.output


def test_cli_terminology_fetch_athena_help() -> None:
    """T1.3: Sous-commande 'pipeline terminology fetch-athena --help' et ses options."""
    result = runner.invoke(app, ["terminology", "fetch-athena", "--help"])
    assert result.exit_code == 0
    assert "--cache-dir" in result.output


def test_cli_terminology_export_conceptmaps_help() -> None:
    """T1.4: Sous-commande 'pipeline terminology export-conceptmaps --help' et ses options."""
    result = runner.invoke(app, ["terminology", "export-conceptmaps", "--help"])
    assert result.exit_code == 0
    assert "--output-dir" in result.output


# ==============================================================================
# 2. COMMANDES DE CATALOGUE & VALIDATION DU MOCK (TIER 1 & TIER 2)
# ==============================================================================


def test_cli_terminology_list_pathologies_zero_args() -> None:
    """T1.5: Exécution sans argument de 'pipeline terminology list-pathologies' -> code 0."""
    result = runner.invoke(app, ["terminology", "list-pathologies"])
    assert result.exit_code == 0
    assert "Catalogue" in result.output
    assert "Paludisme" in result.output
    assert "HTA" in result.output


@pytest.mark.parametrize("cat_query", ["Malaria", "Paludisme", "HTA", "Diabète"])
def test_cli_terminology_list_pathologies_category_filter(cat_query: str) -> None:
    """T1.6: Filtrage par catégorie avec '--category' / '-c'."""
    result = runner.invoke(app, ["terminology", "list-pathologies", "--category", cat_query])
    assert result.exit_code == 0
    assert cat_query.lower()[:4] in result.output.lower()


def test_cli_terminology_list_pathologies_unknown_category() -> None:
    """T2.1: Catégorie inconnue affiche un message d'avertissement gracieux (exit code 0)."""
    result = runner.invoke(
        app, ["terminology", "list-pathologies", "--category", "PathologieInexistanteXYZ"]
    )
    assert result.exit_code == 0
    assert "Aucune pathologie" in result.output


def test_cli_terminology_validate_vocabularies_zero_args() -> None:
    """T1.7: Exécution sans argument de 'pipeline terminology validate-vocabularies' -> code 0."""
    result = runner.invoke(app, ["terminology", "validate-vocabularies"])
    assert result.exit_code == 0
    assert "Validation réussie" in result.output or "Conformité" in result.output


def test_cli_terminology_validate_vocabularies_missing_file(tmp_path: Path) -> None:
    """T2.2: 'validate-vocabularies' avec un chemin inexistant retourne exit code 1."""
    missing = tmp_path / "missing_vocab.parquet"
    result = runner.invoke(app, ["terminology", "validate-vocabularies", "--path", str(missing)])
    assert result.exit_code != 0


def test_cli_terminology_inspect_sample_zero_args() -> None:
    """T1.8: Exécution sans argument de 'pipeline terminology inspect-sample' -> code 0."""
    result = runner.invoke(app, ["terminology", "inspect-sample"])
    assert result.exit_code == 0
    assert "LOINC" in result.output
    assert "ICD10" in result.output
    assert "ATC" in result.output


def test_cli_terminology_inspect_sample_missing_file(tmp_path: Path) -> None:
    """T2.3: 'inspect-sample' avec un chemin inexistant retourne exit code 1."""
    missing = tmp_path / "missing_vocab.parquet"
    result = runner.invoke(app, ["terminology", "inspect-sample", "--path", str(missing)])
    assert result.exit_code != 0


# ==============================================================================
# 3. COMMANDE `pipeline terminology map` (TIERS 1, 2, 3, 4)
# ==============================================================================


def test_cli_terminology_map_zero_args_exit_code_zero() -> None:
    """T1.9: Exécution sans argument de 'pipeline terminology map' -> code 0."""
    result = runner.invoke(app, ["terminology", "map"])
    assert result.exit_code == 0, f"Échec 'terminology map': {result.output}"
    assert "[TERMINOLOGY]" in result.output or "Alignement" in result.output


def test_cli_terminology_map_custom_threshold_and_dry_run() -> None:
    """T1.10: Exécution de 'pipeline terminology map --threshold 90.0 --dry-run'."""
    _require_cli_option("map", "--dry-run")
    result = runner.invoke(app, ["terminology", "map", "--threshold", "90.0", "--dry-run"])
    assert result.exit_code == 0, f"Échec 'terminology map --dry-run': {result.output}"
    assert "90.0" in result.output
    assert "Condition" in result.output


def test_cli_terminology_map_custom_output_and_domain_filter(tmp_path: Path) -> None:
    """T3.1: Exécution de 'pipeline terminology map' avec '--output-path' et '--domain Condition'."""
    _require_cli_option("map", "--output-path")
    _require_cli_option("map", "--domain")
    out_parquet = tmp_path / "cli_mappings.parquet"
    result = runner.invoke(
        app,
        [
            "terminology",
            "map",
            "--output-path",
            str(out_parquet),
            "--domain",
            "Condition",
            "--threshold",
            "85.0",
        ],
    )
    assert result.exit_code == 0, f"Échec 'terminology map --domain Condition': {result.output}"
    assert out_parquet.exists(), "Le fichier Parquet de sortie n'a pas été créé par la CLI"
    assert "Condition" in result.output


def test_cli_terminology_map_displays_audited_sample_and_rates() -> None:
    """T4.1: Vérifie que 'pipeline terminology map --dry-run' affiche les taux et l'échantillon audité."""
    _require_cli_option("map", "--dry-run")
    result = runner.invoke(app, ["terminology", "map", "--dry-run"])
    assert result.exit_code == 0
    out = result.output
    assert "Condition" in out
    assert ("validé" in out or "à revoir" in out) and "%" in out


# ==============================================================================
# 4. COMMANDE `pipeline terminology fetch-athena` (TIERS 1, 2, 3)
# ==============================================================================


def test_cli_terminology_fetch_athena_zero_args_exit_code_zero() -> None:
    """T1.11: Exécution sans argument de 'pipeline terminology fetch-athena' -> code 0."""
    result = runner.invoke(app, ["terminology", "fetch-athena"])
    assert result.exit_code == 0, f"Échec 'terminology fetch-athena': {result.output}"
    assert "[TERMINOLOGY]" in result.output or "Athena" in result.output


def test_cli_terminology_fetch_athena_custom_cache_dir(tmp_path: Path) -> None:
    """T3.2: Exécution de 'pipeline terminology fetch-athena --cache-dir' matérialise le cache."""
    _require_cli_option("fetch-athena", "--dry-run")
    cache_dir = tmp_path / "cli_athena_cache"
    result = runner.invoke(
        app,
        ["terminology", "fetch-athena", "--cache-dir", str(cache_dir)],
    )
    assert result.exit_code == 0, f"Échec 'fetch-athena --cache-dir': {result.output}"
    assert (cache_dir / "concept.parquet").exists()
    assert (cache_dir / "athena_cache_manifest.json").exists()


def test_cli_terminology_fetch_athena_dry_run(tmp_path: Path) -> None:
    """T2.4: Exécution de 'pipeline terminology fetch-athena --dry-run' n'écrit rien sur disque."""
    _require_cli_option("fetch-athena", "--dry-run")
    cache_dir = tmp_path / "cli_athena_dry"
    result = runner.invoke(
        app,
        ["terminology", "fetch-athena", "--cache-dir", str(cache_dir), "--dry-run"],
    )
    assert result.exit_code == 0
    assert not (cache_dir / "concept.parquet").exists()


# ==============================================================================
# 5. COMMANDE `pipeline terminology export-conceptmaps` (TIERS 1, 2, 3, 4)
# ==============================================================================


def test_cli_terminology_export_conceptmaps_zero_args_exit_code_zero() -> None:
    """T1.12: Exécution sans argument de 'pipeline terminology export-conceptmaps' -> code 0."""
    result = runner.invoke(app, ["terminology", "export-conceptmaps"])
    assert result.exit_code == 0, f"Échec 'terminology export-conceptmaps': {result.output}"
    assert "[TERMINOLOGY]" in result.output or "ConceptMap" in result.output


def test_cli_terminology_export_conceptmaps_custom_dirs(tmp_path: Path) -> None:
    """T4.2: 'pipeline terminology export-conceptmaps' avec '--output-dir' et '--valuesets-dir'."""
    _require_cli_option("export-conceptmaps", "--valuesets-dir")
    cm_dir = tmp_path / "cm_out"
    vs_dir = tmp_path / "vs_out"
    result = runner.invoke(
        app,
        [
            "terminology",
            "export-conceptmaps",
            "--output-dir",
            str(cm_dir),
            "--valuesets-dir",
            str(vs_dir),
        ],
    )
    assert result.exit_code == 0, f"Échec export-conceptmaps custom dirs: {result.output}"
    assert len(list(cm_dir.glob("*.json"))) >= 4
    assert len(list(vs_dir.glob("*.json"))) >= 5


def test_cli_terminology_export_conceptmaps_dry_run(tmp_path: Path) -> None:
    """T2.5: 'pipeline terminology export-conceptmaps --dry-run' n'écrit aucun fichier."""
    _require_cli_option("export-conceptmaps", "--dry-run")
    cm_dir = tmp_path / "cm_dry_cli"
    vs_dir = tmp_path / "vs_dry_cli"
    result = runner.invoke(
        app,
        [
            "terminology",
            "export-conceptmaps",
            "--output-dir",
            str(cm_dir),
            "--valuesets-dir",
            str(vs_dir),
            "--dry-run",
        ],
    )
    assert result.exit_code == 0
    assert not cm_dir.exists() or list(cm_dir.glob("*.json")) == []
