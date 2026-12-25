"""Tests CLI Typer pour les commandes `pipeline fhir generate` (Étape 12)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from src.cli import app

runner = CliRunner()
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestCLIFhirGenerate:
    """Tests unitaires et d'intégration de la commande `pipeline fhir generate`."""

    def test_fhir_generate_help_displays_french_options(self) -> None:
        result = runner.invoke(app, ["fhir", "generate", "--help"])
        assert result.exit_code == 0
        out = result.output
        assert "--bundle-size" in out
        assert "--canonical-dir" in out
        assert "--output-dir" in out
        assert "--dry-run" in out
        assert "--validate-ig" in out

    def test_fhir_generate_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "dry_out"
        q_dir = tmp_path / "dry_q"
        result = runner.invoke(
            app,
            [
                "fhir",
                "generate",
                "--canonical-dir",
                str(PROJECT_ROOT / "data" / "canonical"),
                "--output-dir",
                str(out_dir),
                "--quarantine-dir",
                str(q_dir),
                "--bundle-size",
                "100",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0, result.output
        assert not out_dir.exists()
        assert "0 brisée" in result.output

    def test_fhir_generate_nominal_to_custom_output_dir(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "gold_fhir"
        q_dir = tmp_path / "quarantine"
        result = runner.invoke(
            app,
            [
                "fhir",
                "generate",
                "--canonical-dir",
                str(PROJECT_ROOT / "data" / "canonical"),
                "--output-dir",
                str(out_dir),
                "--quarantine-dir",
                str(q_dir),
                "--bundle-size",
                "200",
            ],
        )
        assert result.exit_code == 0, result.output
        assert (out_dir / "generation_manifest.json").exists()
        assert (out_dir / "fhir_resource_index.parquet").exists()
        assert len(list((out_dir / "bundles").glob("*.json"))) > 0
        assert len(list((out_dir / "measure_reports").glob("*.json"))) > 0

    def test_fhir_generate_invalid_bundle_size_fails(self) -> None:
        result = runner.invoke(app, ["fhir", "generate", "--bundle-size", "0"])
        assert result.exit_code != 0

    def test_fhir_generate_missing_canonical_dir_fails(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            ["fhir", "generate", "--canonical-dir", str(tmp_path / "nonexistent")],
        )
        assert result.exit_code != 0
