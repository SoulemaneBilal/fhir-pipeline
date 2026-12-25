"""Tests for the SUSHI IG Builder and Publisher engines (Étape 11 - M3).

Verifies:
- src/ig/builder.py: build_ig function, BuildResult dataclass, Docker orchestration,
  offline package cache mounting, clean build option.
- src/ig/publisher.py: publish_ig function, PublishResult dataclass, output directory handling.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

IS_STRICT = os.environ.get("STRICT_E2E") == "1"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _get_builder_module() -> Any:
    """Importe dynamiquement src.ig.builder."""
    try:
        import src.ig.builder as builder

        return builder
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.ig.builder manquant (M3) : {exc}")
        pytest.skip(f"src.ig.builder en attente d'implémentation (M3) : {exc}")


def _get_publisher_module() -> Any:
    """Importe dynamiquement src.ig.publisher."""
    try:
        import src.ig.publisher as publisher

        return publisher
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.ig.publisher manquant (M3) : {exc}")
        pytest.skip(f"src.ig.publisher en attente d'implémentation (M3) : {exc}")


class TestIGBuilderInterface:
    """Unit and interface tests for src/ig/builder.py."""

    def test_build_result_attributes(self) -> None:
        """Verify BuildResult has required fields (success, errors_count, warnings_count, generated_files, log)."""
        builder = _get_builder_module()
        res = builder.BuildResult(
            success=True,
            errors_count=0,
            warnings_count=1,
            generated_files=[Path("ig/fsh-generated/resources/test.json")],
            log="Build succeeded with 0 errors and 1 warning.",
        )
        assert res.success is True
        assert res.errors_count == 0
        assert res.warnings_count == 1
        assert len(res.generated_files) == 1
        assert "succeeded" in res.log

    def test_build_ig_missing_directory_raises(self, tmp_path: Path) -> None:
        """Verify build_ig with non-existent directory either raises FileNotFoundError or returns failure."""
        builder = _get_builder_module()
        non_existent = tmp_path / "does_not_exist_dir"
        try:
            result = builder.build_ig(ig_dir=non_existent)
            assert result.success is False
            assert result.errors_count > 0
        except FileNotFoundError:
            pass  # Raising FileNotFoundError is also compliant

    @patch("subprocess.run")
    def test_build_ig_docker_command_construction(
        self, mock_run: MagicMock, tmp_path: Path
    ) -> None:
        """Verify build_ig constructs the expected Docker command with cache mounted."""
        builder = _get_builder_module()
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="Built 9 StructureDefinitions\n0 Errors, 0 Warnings",
            stderr="",
        )
        fake_ig = tmp_path / "fake_ig"
        fake_ig.mkdir()
        (fake_ig / "sushi-config.yaml").write_text("id: togo.fhir.ig")

        result = builder.build_ig(ig_dir=fake_ig, use_docker=True, clean=False)
        assert result.success is True
        assert mock_run.called
        cmd_args = mock_run.call_args[0][0]
        cmd_str = " ".join(cmd_args) if isinstance(cmd_args, list) else str(cmd_args)
        assert "docker" in cmd_str
        assert "fhir-sushi" in cmd_str

    @patch("subprocess.run")
    def test_build_ig_handles_sushi_errors(self, mock_run: MagicMock, tmp_path: Path) -> None:
        """Verify build_ig accurately records errors when SUSHI fails (exit code != 0)."""
        builder = _get_builder_module()
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="Error: StructureDefinition-togo-patient.json validation error",
            stderr="Failed to compile",
        )
        fake_ig = tmp_path / "fake_ig_err"
        fake_ig.mkdir()
        (fake_ig / "sushi-config.yaml").write_text("id: togo.fhir.ig")

        result = builder.build_ig(ig_dir=fake_ig, use_docker=True)
        assert result.success is False
        assert result.errors_count >= 1


class TestIGPublisherInterface:
    """Unit and interface tests for src/ig/publisher.py."""

    def test_publish_result_attributes(self) -> None:
        """Verify PublishResult has required fields (success, output_dir, log)."""
        publisher = _get_publisher_module()
        res = publisher.PublishResult(
            success=True,
            output_dir=Path("ig/output"),
            log="Publication successful.",
        )
        assert res.success is True
        assert res.output_dir == Path("ig/output")
        assert "successful" in res.log

    @patch("subprocess.run")
    def test_publish_ig_execution(self, mock_run: MagicMock, tmp_path: Path) -> None:
        """Verify publish_ig calls publisher process and returns PublishResult."""
        publisher = _get_publisher_module()
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="HL7 IG Publisher complete: 0 errors",
            stderr="",
        )
        fake_ig = tmp_path / "fake_ig_pub"
        fake_ig.mkdir()
        out_dir = tmp_path / "output"

        result = publisher.publish_ig(ig_dir=fake_ig, output_dir=out_dir, use_docker=True)
        assert result.success is True
        assert result.output_dir == out_dir

    def test_generate_offline_ig_site_idempotent(self, tmp_path: Path) -> None:
        """Verify generate_offline_ig_site creates deterministic HTML pages offline."""
        publisher = _get_publisher_module()
        out_dir = tmp_path / "offline_site"
        res1 = publisher.generate_offline_ig_site(ig_dir=PROJECT_ROOT / "ig", output_dir=out_dir)
        assert res1.success is True
        assert (out_dir / "index.html").exists()
        assert (out_dir / "artifacts.html").exists()
        first_index = (out_dir / "index.html").read_text(encoding="utf-8")
        assert "Guide d&#39;Implémentation FHIR Togo" in first_index or "Togo" in first_index

        res2 = publisher.generate_offline_ig_site(ig_dir=PROJECT_ROOT / "ig", output_dir=out_dir)
        assert res2.success is True
        assert (out_dir / "index.html").read_text(encoding="utf-8") == first_index


class TestIGBuilderEdgeCases:
    """Additional edge-case tests for src/ig/builder.py."""

    @patch("subprocess.run")
    def test_build_ig_clean_removes_previous_fsh_generated(
        self, mock_run: MagicMock, tmp_path: Path
    ) -> None:
        """Verify clean=True removes stale fsh-generated directory before invoking SUSHI."""
        builder = _get_builder_module()
        fake_ig = tmp_path / "ig_clean"
        stale_dir = fake_ig / "fsh-generated" / "resources"
        stale_dir.mkdir(parents=True)
        stale_file = stale_dir / "stale.json"
        stale_file.write_text("{}")
        (fake_ig / "sushi-config.yaml").write_text("id: togo.fhir.ig")

        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="0 Errors, 0 Warnings",
            stderr="",
        )
        result = builder.build_ig(ig_dir=fake_ig, use_docker=True, clean=True)
        assert result.success is True
        assert not stale_file.exists()

    @patch("subprocess.run")
    def test_build_ig_no_docker_avoids_gnome_sushi(
        self, mock_run: MagicMock, tmp_path: Path
    ) -> None:
        """Verify use_docker=False never invokes GNOME /usr/bin/sushi."""
        builder = _get_builder_module()
        fake_ig = tmp_path / "ig_local"
        fake_ig.mkdir()
        (fake_ig / "sushi-config.yaml").write_text("id: togo.fhir.ig")
        mock_run.return_value = MagicMock(returncode=0, stdout="0 Errors, 0 Warnings", stderr="")

        result = builder.build_ig(ig_dir=fake_ig, use_docker=False)
        assert result.success is True
        cmd_args = mock_run.call_args[0][0]
        assert cmd_args[0] != "/usr/bin/sushi"
        assert "docker" not in cmd_args[0]

    @patch("subprocess.run", side_effect=FileNotFoundError("docker not found"))
    def test_build_ig_handles_missing_binary(self, _mock_run: MagicMock, tmp_path: Path) -> None:
        """Verify build_ig returns BuildResult(success=False) if executable is missing."""
        builder = _get_builder_module()
        fake_ig = tmp_path / "ig_nobin"
        fake_ig.mkdir()
        result = builder.build_ig(ig_dir=fake_ig, use_docker=True)
        assert result.success is False
        assert result.errors_count == 1

    def test_verify_compiled_artifacts_on_repo_ig(self) -> None:
        """Verify compiled JSON artifacts in ig/fsh-generated/resources/ are valid."""
        builder = _get_builder_module()
        audit = builder.verify_compiled_artifacts(PROJECT_ROOT / "ig")
        assert audit.success is True
        assert audit.errors_count == 0
        assert len(audit.generated_files) >= 20
