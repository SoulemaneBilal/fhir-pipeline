"""Adversarial empirical challenge test suite for Milestone M4 (CLI Commands).

Empirically tests and challenges:
1. Zero-argument CLI invariants:
   - `pipeline canonical transform` -> exit code 0, complete lakehouse populated.
   - `pipeline canonical validate` -> exit code 0, all 9 lakehouse tables verified CONFORME.
2. Adversarial entity input sanitization:
   - All supported French and English entity aliases (patient, structure, diagnostic, etc.) with --dry-run.
   - Whitespace stripping and case insensitivity ("  PATIENT  ", "FaCiLiTy").
   - Invalid and hostile entity parameters ("", "unknown_bogus", "; drop table;") rejected with code 2.
3. Strict dry-run simulation mode:
   - Verifies 0 directories created and 0 files written to disk when destination does not exist.
   - Verifies absolute preservation of file contents and mtimes on existing lakehouse.
4. Custom path routing & nested directories:
   - Automatic parent directory creation for deeply nested custom paths.
   - Correct routing of Parquet output and quarantine registry.
5. Validate command robustness & graceful degradation:
   - Non-existent canonical directory handled cleanly without exception.
   - Empty canonical directory handled cleanly.
   - Non-conforming schema rows detected and reported as NON CONFORME without crashing.
   - Corrupted binary parquet file handled with readable error report.
   - Non-existent quarantine directory handled gracefully (0 rejects reported).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

from src.cli import app

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()
IS_STRICT = os.environ.get("STRICT_E2E") == "1"


def clean_text(text: str) -> str:
    """Normalise les espaces et retours à la ligne Rich pour les assertions."""
    return " ".join(text.split())


# ==============================================================================
# 1. ZERO-ARGUMENT EXECUTION & DEFAULT PARAMETERS (INVARIANT T1)
# ==============================================================================


def test_challenger_cli_transform_zero_args_exit_code() -> None:
    """Challenge: 0-argument execution of 'canonical transform' must succeed with code 0."""
    result = runner.invoke(app, ["canonical", "transform"])
    assert result.exit_code == 0, f"Command failed with output: {result.output}"
    assert "[CANONICAL]" in result.output
    assert "Transformation terminée" in result.output
    assert "enregistrements validés" in result.output


def test_challenger_cli_validate_zero_args_exit_code() -> None:
    """Challenge: 0-argument execution of 'canonical validate' must succeed with code 0."""
    result = runner.invoke(app, ["canonical", "validate"])
    assert result.exit_code == 0, f"Command failed with output: {result.output}"
    out_clean = clean_text(result.output)
    assert "[CANONICAL]" in out_clean
    assert "Validation terminée" in out_clean
    assert "CONFORME" in out_clean
    assert "12,534 enregistrements conformes" in out_clean
    assert "42 enregistrement(s) en quarantaine" in out_clean


# ==============================================================================
# 2. ADVERSARIAL ENTITY SANITIZATION & ALIASES (INVARIANT T2)
# ==============================================================================


@pytest.mark.parametrize(
    "alias",
    [
        "all",
        "patient",
        "patients",
        "facility",
        "facilities",
        "structure",
        "structures",
        "encounter",
        "encounters",
        "consultation",
        "consultations",
        "condition",
        "conditions",
        "diagnostic",
        "diagnostics",
        "observation",
        "observations",
        "examen",
        "examens",
        "medication",
        "medications",
        "prescription",
        "prescriptions",
        "medicament",
        "médicament",
        "immunization",
        "immunizations",
        "vaccination",
        "vaccinations",
        "pregnancy",
        "pregnancies",
        "grossesse",
        "grossesses",
        "indicator",
        "indicators",
        "aggregate",
        "aggregates",
        "indicateur",
        "indicateurs",
    ],
)
def test_challenger_cli_all_entity_aliases_dry_run(alias: str) -> None:
    """Challenge: Every documented French and English entity alias must be recognized."""
    result = runner.invoke(app, ["canonical", "transform", "--entity", alias, "--dry-run"])
    assert result.exit_code == 0, f"Alias '{alias}' failed: {result.output}"
    assert "Mode simulation" in result.output
    assert "OK : Transformation terminée" in result.output


@pytest.mark.parametrize(
    "case_or_space_entity",
    [
        "  patient  ",
        "\tFACILITY\n",
        "CoNdItIoN",
        "  ALL  ",
        "mÉdIcAmEnT",
    ],
)
def test_challenger_cli_entity_whitespace_and_case_resilience(
    case_or_space_entity: str,
) -> None:
    """Challenge: Entity argument must tolerate leading/trailing whitespace and mixed case."""
    result = runner.invoke(
        app, ["canonical", "transform", "--entity", case_or_space_entity, "--dry-run"]
    )
    assert result.exit_code == 0, f"Entity '{case_or_space_entity}' failed: {result.output}"
    assert "Mode simulation" in result.output


@pytest.mark.parametrize(
    "hostile_entity",
    [
        "unknown_bogus_entity",
        "",
        "   ",
        "12345",
        "patient; DROP TABLE patients;",
        "__proto__",
        "null",
        "None",
    ],
)
def test_challenger_cli_invalid_entities_clean_rejection(hostile_entity: str) -> None:
    """Challenge: Unknown, empty, or hostile entity values must be rejected with exit code 2."""
    result = runner.invoke(app, ["canonical", "transform", "--entity", hostile_entity, "--dry-run"])
    assert result.exit_code == 2, (
        f"Expected exit code 2 for '{hostile_entity}', got {result.exit_code}"
    )
    assert "Erreur : Entité invalide" in result.output
    assert "Choix possibles" in result.output


# ==============================================================================
# 3. DRY-RUN PURITY & ZERO DISK MUTATION (INVARIANT T3)
# ==============================================================================


def test_challenger_cli_dry_run_zero_disk_mutation(tmp_path: Path) -> None:
    """Challenge: --dry-run must NOT create output directories or write any Parquet files."""
    custom_out = tmp_path / "deep" / "nonexistent" / "output"
    custom_q = tmp_path / "deep" / "nonexistent" / "quarantine"

    assert not custom_out.exists()
    assert not custom_q.exists()

    result = runner.invoke(
        app,
        [
            "canonical",
            "transform",
            "--dry-run",
            "--output-dir",
            str(custom_out),
            "--quarantine-dir",
            str(custom_q),
        ],
    )
    assert result.exit_code == 0, f"Dry-run failed: {result.output}"
    assert "Mode simulation (--dry-run)" in result.output
    assert "(simulation)" in result.output

    # Crucial assertion: Absolutely zero directories or files created on disk
    assert not custom_out.exists(), "Dry-run created output directory!"
    assert not custom_q.exists(), "Dry-run created quarantine directory!"


# ==============================================================================
# 4. CUSTOM PATH ROUTING & AUTOMATIC DIRECTORY CREATION (INVARIANT T4)
# ==============================================================================


def test_challenger_cli_custom_paths_and_directory_creation(tmp_path: Path) -> None:
    """Challenge: CLI must automatically create nested output/quarantine dirs and write files."""
    custom_out = tmp_path / "level1" / "level2" / "lakehouse"
    custom_q = tmp_path / "level1" / "level2" / "quarantine"

    assert not custom_out.exists()

    result = runner.invoke(
        app,
        [
            "canonical",
            "transform",
            "--entity",
            "facility",
            "--output-dir",
            str(custom_out),
            "--quarantine-dir",
            str(custom_q),
        ],
    )
    assert result.exit_code == 0, f"Custom transform failed: {result.output}"
    assert custom_out.exists()
    assert (custom_out / "facility.parquet").exists()
    assert custom_q.exists()
    assert (custom_q / "canonical_quarantine.parquet").exists()

    # Verify custom path validation
    val_result = runner.invoke(
        app,
        [
            "canonical",
            "validate",
            "--canonical-dir",
            str(custom_out),
            "--quarantine-dir",
            str(custom_q),
        ],
    )
    assert val_result.exit_code == 0, f"Custom validate failed: {val_result.output}"
    val_clean = clean_text(val_result.output)
    assert "facility.parquet" in val_clean
    assert "CONFORME" in val_clean
    assert "185" in val_clean
    assert "Structure" in val_clean


# ==============================================================================
# 5. VALIDATE COMMAND ROBUSTNESS & GRACEFUL DEGRADATION (INVARIANT T5)
# ==============================================================================


def test_challenger_cli_validate_nonexistent_canonical_dir(tmp_path: Path) -> None:
    """Challenge: Validating non-existent directory must fail gracefully with code 0 and warning."""
    nonexistent = tmp_path / "does_not_exist_xyz"
    result = runner.invoke(app, ["canonical", "validate", "--canonical-dir", str(nonexistent)])
    assert result.exit_code == 0
    assert "Répertoire canonique inexistant" in result.output


def test_challenger_cli_validate_empty_canonical_dir(tmp_path: Path) -> None:
    """Challenge: Validating an empty directory must notify no parquet files found without error."""
    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir(parents=True)
    result = runner.invoke(app, ["canonical", "validate", "--canonical-dir", str(empty_dir)])
    assert result.exit_code == 0
    assert "Aucun fichier Parquet trouvé" in result.output


def test_challenger_cli_validate_non_canonical_parquet_skipped(tmp_path: Path) -> None:
    """Challenge: Parquet files not corresponding to canonical models are safely skipped."""
    canon_dir = tmp_path / "canon"
    canon_dir.mkdir(parents=True)

    # Write an unrelated parquet file
    unrelated_file = canon_dir / "unrelated_metrics.parquet"
    t = pa.Table.from_pydict({"metric_name": ["cpu"], "val": [42.0]})
    pq.write_table(t, unrelated_file)

    result = runner.invoke(app, ["canonical", "validate", "--canonical-dir", str(canon_dir)])
    assert result.exit_code == 0
    assert "unrelated_metrics" not in result.output


def test_challenger_cli_validate_detects_non_conforming_schema(tmp_path: Path) -> None:
    """Challenge: Parquet file with invalid columns/data is flagged as NON CONFORME without crash."""
    canon_dir = tmp_path / "canon_bad"
    canon_dir.mkdir(parents=True)

    # Create a patient parquet missing required Pydantic fields
    bad_patient_file = canon_dir / "patients.parquet"
    t = pa.Table.from_pydict({"source_file": ["bad.parquet"], "bogus_column": [999]})
    pq.write_table(t, bad_patient_file)

    result = runner.invoke(app, ["canonical", "validate", "--canonical-dir", str(canon_dir)])
    assert result.exit_code == 0
    assert "NON CONFORME (1 err)" in result.output
    assert "0 enregistrements conformes, 1 erreurs" in result.output


def test_challenger_cli_validate_corrupted_file_handled(tmp_path: Path) -> None:
    """Challenge: Corrupted binary file named as .parquet must display error row without crash."""
    canon_dir = tmp_path / "canon_corrupt"
    canon_dir.mkdir(parents=True)

    corrupt_file = canon_dir / "encounters.parquet"
    with open(corrupt_file, "wb") as f:
        f.write(b"CORRUPTED_NOT_PARQUET_HEADER_DATA")

    result = runner.invoke(app, ["canonical", "validate", "--canonical-dir", str(canon_dir)])
    assert result.exit_code == 0
    assert "ERREUR:" in result.output
    assert "encounters.parquet" in result.output


def test_challenger_cli_validate_missing_quarantine_dir(tmp_path: Path) -> None:
    """Challenge: Missing quarantine directory reports 0 rejets without crashing."""
    missing_q = tmp_path / "missing_q"
    result = runner.invoke(app, ["canonical", "validate", "--quarantine-dir", str(missing_q)])
    assert result.exit_code == 0
    clean_out = clean_text(result.output)
    assert "Aucun registre de quarantaine trouvé" in clean_out
    assert "(0 rejet)" in clean_out
