"""Tests for Typer CLI commands for the Togo FHIR Implementation Guide (Étape 11).

Covers:
- `pipeline ig --help` : presence of subcommands (build, publish, validate) and French help.
- `pipeline ig build --help` : options --ig-dir, --docker/--no-docker.
- `pipeline ig publish --help` : options --output-dir.
- `pipeline ig validate --help` : options --profiles.
- Nominal execution of commands and error handling for invalid options.
"""

from __future__ import annotations

import os

from typer.testing import CliRunner

from src.cli import app

runner = CliRunner()
IS_STRICT = os.environ.get("STRICT_E2E") == "1"


class TestCLIIgGroup:
    """Tests for the Typer 'ig' command group registration and help messages."""

    def test_cli_ig_group_registered_in_main_app(self) -> None:
        """Verify the 'ig' command group is added to the main Typer app."""
        result = runner.invoke(app, ["ig", "--help"])
        assert result.exit_code == 0, f"Erreur 'ig --help': {result.output}"
        out_lower = result.output.lower()
        assert "guide d'implémentation" in out_lower or "shorthand" in out_lower
        assert "build" in out_lower
        assert "publish" in out_lower
        assert "validate" in out_lower

    def test_cli_ig_no_args_displays_help(self) -> None:
        """Verify calling 'pipeline ig' with no args prints help text."""
        result = runner.invoke(app, ["ig"])
        # With no_args_is_help=True, Typer returns exit code 0 or 2 depending on version
        assert "Usage" in result.output or "build" in result.output


class TestCLIIgBuildCommand:
    """Tests for 'pipeline ig build' command options and execution."""

    def test_cli_ig_build_help_options(self) -> None:
        """Verify 'ig build --help' lists --docker/--no-docker and --ig-dir options."""
        result = runner.invoke(app, ["ig", "build", "--help"])
        assert result.exit_code == 0
        output = result.output
        assert "--docker" in output or "--no-docker" in output
        assert "--ig-dir" in output

    def test_cli_ig_build_execution_nominal(self) -> None:
        """Verify 'pipeline ig build' runs with exit code 0."""
        result = runner.invoke(app, ["ig", "build"])
        assert result.exit_code == 0, f"Erreur 'ig build': {result.output}"
        assert "compilation" in result.output.lower() or "sushi" in result.output.lower()

    def test_cli_ig_build_with_custom_ig_dir(self, tmp_path) -> None:
        """Verify 'pipeline ig build --ig-dir PATH' accepts custom path."""
        fake_ig = tmp_path / "custom_ig"
        fake_ig.mkdir()
        result = runner.invoke(app, ["ig", "build", "--ig-dir", str(fake_ig)])
        assert result.exit_code == 0
        assert str(fake_ig) in result.output

    def test_cli_ig_build_no_docker_flag(self) -> None:
        """Verify 'pipeline ig build --no-docker' is parsed properly."""
        result = runner.invoke(app, ["ig", "build", "--no-docker"])
        assert result.exit_code == 0
        assert (
            "Docker=False" in result.output
            or "no-docker" in result.output.lower()
            or "false" in result.output.lower()
        )


class TestCLIIgPublishCommand:
    """Tests for 'pipeline ig publish' command options and execution."""

    def test_cli_ig_publish_help_options(self) -> None:
        """Verify 'ig publish --help' lists --output-dir option."""
        result = runner.invoke(app, ["ig", "publish", "--help"])
        assert result.exit_code == 0
        assert "--output-dir" in result.output

    def test_cli_ig_publish_execution_nominal(self) -> None:
        """Verify 'pipeline ig publish' runs with exit code 0."""
        result = runner.invoke(app, ["ig", "publish"])
        assert result.exit_code == 0, f"Erreur 'ig publish': {result.output}"
        assert "publication" in result.output.lower() or "output" in result.output.lower()

    def test_cli_ig_publish_with_custom_output_dir(self, tmp_path) -> None:
        """Verify 'pipeline ig publish --output-dir PATH' accepts custom path."""
        out_dir = tmp_path / "site_out"
        result = runner.invoke(app, ["ig", "publish", "--output-dir", str(out_dir)])
        assert result.exit_code == 0
        assert str(out_dir) in result.output


class TestCLIIgValidateCommand:
    """Tests for 'pipeline ig validate' command options and execution."""

    def test_cli_ig_validate_help_options(self) -> None:
        """Verify 'ig validate --help' lists --profiles option."""
        result = runner.invoke(app, ["ig", "validate", "--help"])
        assert result.exit_code == 0
        assert "--profiles" in result.output

    def test_cli_ig_validate_execution_nominal(self) -> None:
        """Verify 'pipeline ig validate' runs with exit code 0."""
        result = runner.invoke(app, ["ig", "validate"])
        assert result.exit_code == 0, f"Erreur 'ig validate': {result.output}"
        assert "validation" in result.output.lower()

    def test_cli_ig_validate_with_specific_profile(self) -> None:
        """Verify 'pipeline ig validate --profiles TogoPatient' filters by profile."""
        result = runner.invoke(app, ["ig", "validate", "--profiles", "TogoPatient"])
        assert result.exit_code == 0
        assert "TogoPatient" in result.output


class TestCLIIgInvalidArguments:
    """Tests for handling invalid CLI arguments and flags."""

    def test_cli_ig_unknown_subcommand_fails(self) -> None:
        """Verify calling an unknown subcommand on 'pipeline ig' exits with error."""
        result = runner.invoke(app, ["ig", "nonexistent-subcommand"])
        assert result.exit_code != 0

    def test_cli_ig_unknown_option_fails(self) -> None:
        """Verify passing an unrecognized flag exits with error."""
        result = runner.invoke(app, ["ig", "build", "--unknown-flag-xyz"])
        assert result.exit_code != 0
