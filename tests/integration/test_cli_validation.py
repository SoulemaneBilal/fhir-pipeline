"""Tests CLI Typer pour la commande `pipeline fhir validate` (Étape 13)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from src.cli import app

runner = CliRunner()
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestCLIFhirValidate:
    """Tests unitaires et d'intégration de `pipeline fhir validate`."""

    def test_fhir_validate_help_lists_options(self) -> None:
        result = runner.invoke(app, ["fhir", "validate", "--help"])
        assert result.exit_code == 0
        out = result.output
        assert "--validator-jar" in out
        assert "--engine" in out
        assert "--strict" in out
        assert "--dry-run" in out
        assert "--quarantine-dir" in out

    def test_fhir_validate_dry_run_exits_zero(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "dry_val"
        result = runner.invoke(
            app,
            [
                "fhir",
                "validate",
                "--input-dir",
                str(PROJECT_ROOT / "data" / "gold" / "fhir"),
                "--output-dir",
                str(out_dir),
                "--quarantine-dir",
                str(tmp_path / "q"),
                "--report-dir",
                str(tmp_path / "rep"),
                "--engine",
                "local",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0, result.output
        assert not out_dir.exists()
        assert "togo_ig_local" in result.output

    def test_fhir_validate_strict_without_jar_fails(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            [
                "fhir",
                "validate",
                "--validator-jar",
                str(tmp_path / "absent.jar"),
                "--engine",
                "hl7",
                "--strict",
            ],
        )
        assert result.exit_code != 0

    def test_fhir_validate_invalid_engine_fails(self) -> None:
        result = runner.invoke(app, ["fhir", "validate", "--engine", "invalid_engine"])
        assert result.exit_code != 0
