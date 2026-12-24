"""Test de bout en bout complet sur 100 patients synthétiques (Critère Étape 20).

Vérifie que l'intégralité du pipeline (Étapes 3 à 19 : génération de 100 patients
synthétiques + 5 280 agrégats DHIS2, dégradation 15 %, ingestion Raw/Bronze,
profilage, nettoyage Silver, rapprochement Splink, modèle canonique, mapping
terminologique, FHIR R4 + validation, exports DHIS2 JSON/ADX, OMOP CDM 5.4 +
Achilles/DQD strict, exports IA Pandera/Datasheet, rapport avant/après et scan de
secrets) s'exécute sans erreur dans un espace de travail totalement vierge.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pandas as pd

from src.loading.dhis2_export import export_measure_reports_to_dhis2
from src.reporting import generate_before_after_report
from src.security import scan_repository_secrets

if TYPE_CHECKING:
    from pathlib import Path


def test_end_to_end_pipeline_on_100_synthetic_patients(tmp_path: Path) -> None:
    """Exécute le pipeline complet de bout en bout sur N=100 patients synthétiques."""
    ws = tmp_path / "e2e_100_patients_ws"

    report, md_path, json_path = generate_before_after_report(
        workspace_dir=ws,
        patient_count=100,
        seed=42,
        from_clean=True,
    )

    assert md_path is not None and md_path.exists()
    assert json_path is not None and json_path.exists()
    assert report.bootstrapped_from_clean is True
    assert report.bootstrap_commands_executed == 18

    # 1. Cohorte de 100 patients vérifiée de la Vérité Terrain jusqu'aux couches OMOP et IA
    df_truth_pts = pd.read_parquet(ws / "data/truth/patients.parquet")
    assert len(df_truth_pts) == 100

    assert report.patient_matching.mpi_master_patients == 100
    assert report.patient_matching.silver_input_records >= 100

    con = duckdb.connect(str(ws / "data/gold/omop/omop_cdm.duckdb"), read_only=True)
    try:
        n_omop_person = con.execute("SELECT COUNT(*) FROM cdm54.person").fetchone()
        assert n_omop_person is not None and int(n_omop_person[0]) == 100
        n_achilles = con.execute("SELECT COUNT(*) FROM results.achilles_analysis").fetchone()
        assert n_achilles is not None and int(n_achilles[0]) == 21
    finally:
        con.close()

    df_ai_pf = pd.read_parquet(ws / "data/gold/ai/patient_features.parquet")
    df_ai_pt = pd.read_parquet(ws / "data/gold/ai/patient_targets.parquet")
    assert len(df_ai_pf) == 100 and len(df_ai_pt) == 100

    # 2. Invariants qualité FHIR R4, DHIS2 (JSON + ADX), OMOP DQD et Pandera IA
    assert report.quality.silver_overall_score >= report.quality.bronze_overall_score
    assert report.quality.fhir_valid_rate_pct == 100.0
    assert report.quality.omop_fk_orphans == 0
    assert report.quality.omop_dqd_blocking_checks == 0
    assert report.quality.ai_pandera_tables_passed == 10
    assert report.quality.ai_direct_identifier_leaks == 0
    assert report.recovery.overall_accounted_rate_pct == 100.0
    assert report.recovery.dhis2_recovered_count == 5280

    # 3. Export destination DHIS2 (dataValueSets JSON + IHE ADX XML) sur les MeasureReport validés
    dhis2_out = ws / "data/gold/fhir/dhis2_exports"
    dhis2_summary = export_measure_reports_to_dhis2(
        validated_dir=ws / "data/gold/fhir/validated",
        output_dir=dhis2_out,
    )
    assert dhis2_summary.data_values_count == 5280
    assert dhis2_summary.json_valid is True
    assert dhis2_summary.adx_valid is True

    # 4. Zéro secret dans les artefacts générés
    sec_scan = scan_repository_secrets(ws, use_git_ls_files=False, include_tests=True)
    assert sec_scan.passed is True
    assert (
        json.loads(json_path.read_text(encoding="utf-8"))["patient_matching"]["mpi_master_patients"]
        == 100
    )
