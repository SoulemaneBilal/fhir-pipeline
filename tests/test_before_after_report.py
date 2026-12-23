"""Tests automatisés du Rapport Avant / Après et régénération sur dépôt propre (Étape 18)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from src.cli import app
from src.reporting import (
    BEFORE_AFTER_JSON_FILENAME,
    BEFORE_AFTER_MD_FILENAME,
    generate_before_after_report,
    missing_pipeline_artifacts,
)

runner = CliRunner()


def test_cli_report_before_after_help_in_french() -> None:
    """Vérifie l'aide CLI en français et la présence des options clés."""
    res = runner.invoke(app, ["report", "before-after", "--help"])
    assert res.exit_code == 0, res.output
    for opt in ("--workspace-dir", "--auto-bootstrap", "--from-clean", "--patients", "--dry-run"):
        assert opt in res.output


def test_missing_artifacts_and_no_auto_bootstrap_guard(tmp_path: Path) -> None:
    """Sur un répertoire vide, --no-auto-bootstrap échoue explicitement sans rien inventer."""
    empty_ws = tmp_path / "empty_ws"
    empty_ws.mkdir()

    missing = missing_pipeline_artifacts(empty_ws)
    assert len(missing) >= 15

    with pytest.raises(FileNotFoundError, match="Artefacts amont manquants"):
        generate_before_after_report(
            workspace_dir=empty_ws,
            auto_bootstrap=False,
        )

    res = runner.invoke(
        app,
        ["report", "before-after", "--workspace-dir", str(empty_ws), "--no-auto-bootstrap"],
    )
    assert res.exit_code == 1


def test_one_command_regeneration_from_clean_empty_workspace(tmp_path: Path) -> None:
    """Critère de validation Étape 18 : régénération en UNE commande depuis un espace vierge."""
    clean_ws = tmp_path / "clean_repo_clone"
    assert not clean_ws.exists()

    # Une seule commande CLI peuple tout l'espace vierge et génère le rapport complet
    res1 = runner.invoke(
        app,
        [
            "report",
            "before-after",
            "--workspace-dir",
            str(clean_ws),
            "--patients",
            "80",
            "--seed",
            "42",
        ],
    )
    assert res1.exit_code == 0, f"Échec régénération depuis dépôt propre :\n{res1.output}"

    md_path = clean_ws / "docs/reports" / BEFORE_AFTER_MD_FILENAME
    json_path = clean_ws / "docs/reports" / BEFORE_AFTER_JSON_FILENAME
    assert md_path.exists() and json_path.exists()

    payload1 = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload1["bootstrapped_from_clean"] is True
    assert payload1["bootstrap_commands_executed"] == 18

    # Vérification mathématique des 5 piliers générés depuis zéro
    q = payload1["quality"]
    assert q["silver_overall_score"] >= q["bronze_overall_score"]
    assert q["total_cells_cleaned"] > 0
    assert q["fhir_valid_rate_pct"] == 100.0
    assert q["omop_fk_orphans"] == 0
    assert q["omop_dqd_blocking_checks"] == 0
    assert q["ai_pandera_tables_passed"] == 10
    assert q["ai_direct_identifier_leaks"] == 0

    rec = payload1["recovery"]
    assert rec["overall_accounted_rate_pct"] == 100.0
    assert rec["dhis2_recovered_count"] == 5280
    assert rec["dhis2_recovery_rate_pct"] == 100.0

    term = payload1["terminology"]
    assert term["overall_mapping_rate_pct"] > 80.0
    assert len(term["by_domain"]) == 3

    mpi = payload1["patient_matching"]
    assert mpi["mpi_master_patients"] == 80
    assert mpi["silver_input_records"] >= 80
    assert mpi["precision_pct"] >= 90.0

    # Seconde exécution sans --from-clean : réutilise les artefacts sans ré-amorçage
    out2 = tmp_path / "fast_out"
    res2 = runner.invoke(
        app,
        [
            "report",
            "before-after",
            "--workspace-dir",
            str(clean_ws),
            "--output-dir",
            str(out2),
        ],
    )
    assert res2.exit_code == 0, res2.output
    payload2 = json.loads((out2 / BEFORE_AFTER_JSON_FILENAME).read_text(encoding="utf-8"))
    assert payload2["bootstrapped_from_clean"] is False
    assert payload2["bootstrap_commands_executed"] == 0
    assert payload2["quality"] == payload1["quality"]
    assert payload2["recovery"] == payload1["recovery"]
    assert payload2["terminology"] == payload1["terminology"]


def test_real_repository_before_after_report_and_dry_run(tmp_path: Path) -> None:
    """Valide le rapport consolidé sur la cohorte principale N=1000 et le mode --dry-run."""
    if missing_pipeline_artifacts(Path(".")):
        if os.environ.get("STRICT_E2E") == "1":
            pytest.fail("Artefacts du dépôt principal absents en mode STRICT_E2E=1.")
        pytest.skip("Artefacts locaux non générés.")

    # 1. Mode --dry-run : aucun fichier écrit
    dry_dir = tmp_path / "dry_out"
    rep_dry, md_dry, js_dry = generate_before_after_report(
        workspace_dir=Path("."),
        output_dir=dry_dir,
        auto_bootstrap=False,
        dry_run=True,
    )
    assert md_dry is None and js_dry is None
    assert not dry_dir.exists()
    assert rep_dry.patient_matching.mpi_master_patients == 1000

    # 2. Génération complète dans tmp_path
    out_dir = tmp_path / "real_rep"
    report, md_path, json_path = generate_before_after_report(
        workspace_dir=Path("."),
        output_dir=out_dir,
        auto_bootstrap=False,
    )
    assert md_path is not None and md_path.exists()
    assert json_path is not None and json_path.exists()

    assert report.quality.silver_overall_score > report.quality.bronze_overall_score
    assert report.recovery.clinical_truth_total == 7011
    assert report.recovery.dhis2_truth_count == 5280
    assert report.recovery.overall_accounted_rate_pct == 100.0
    assert report.rejections.total_rejected == 42
    assert report.terminology.overall_omop_concept_zero_rate_pct == 0.0
    assert report.patient_matching.f1_score_pct == 100.0

    md_text = md_path.read_text(encoding="utf-8")
    for section in (
        "## Synthèse Exécutive de Bout en Bout",
        "## 1. Comparaison Qualité Initiale vs Finale",
        "## 2. Taux de Récupération face à la Vérité Terrain",
        "## 3. Registre Consolidé des Rejets et Quarantaines par Cause",
        "## 4. Performance du Mapping Terminologique et Couverture OMOP",
        "## 5. Performance du Rapprochement de Patients",
        "```mermaid",
    ):
        assert section in md_text, f"Section absente de before_after_report.md : {section}"
