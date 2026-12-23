"""Amorçage automatique déterministe du pipeline Medallion depuis un dépôt propre (Étape 18).

Garantit que la commande `pipeline report before-after` peut régénérer l'intégralité
du rapport à partir d'un dépôt fraîchement cloné (`data/` vide) ou d'un espace de
travail temporaire vierge en une seule commande.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parent.parent.parent

REQUIRED_WORKSPACE_ARTIFACTS: tuple[str, ...] = (
    "data/truth/patients.parquet",
    "data/truth/dhis2/dhis2_data_values.parquet",
    "data/degraded/alterations_log.parquet",
    "data/silver/patients.parquet",
    "data/silver/cleaning_audit_log.parquet",
    "data/silver/patient_mpi_linkage.parquet",
    "data/canonical/patients.parquet",
    "data/gold/fhir/validated",
    "data/gold/omop/omop_cdm.duckdb",
    "data/gold/ai/export_manifest.json",
    "docs/reports/profiling_bronze.json",
    "docs/reports/profiling_silver.json",
    "docs/reports/terminology_mapping_report.json",
    "docs/reports/fhir_validation_report.json",
    "docs/reports/omop_etl_report.json",
    "docs/reports/omop_dqd/dqd_results.json",
)

VERSIONED_STATIC_ASSETS: tuple[str, ...] = (
    "config",
    "terminology/sample_vocabularies.parquet",
    "data/reference/togo_health_geography.parquet",
    "ig/fsh-generated",
    "docker/postgres/omop_cdm_54_ddl.sql",
    "docs/journal/A_VALIDER.md",
)


def missing_pipeline_artifacts(workspace_dir: Path) -> list[str]:
    """Liste les artefacts Medallion ou rapports amont absents de `workspace_dir`."""
    ws = Path(workspace_dir)
    missing: list[str] = []
    for rel in REQUIRED_WORKSPACE_ARTIFACTS:
        p = ws / rel
        if not p.exists() or (p.is_dir() and not any(p.rglob("*.json"))):
            missing.append(rel)
    return missing


def _stage_static_assets_if_external(workspace_dir: Path) -> None:
    """Copie les petits référentiels versionnés si `workspace_dir` est un dossier externe."""
    ws = Path(workspace_dir).resolve()
    if ws == REPO_ROOT:
        return

    for rel in VERSIONED_STATIC_ASSETS:
        src = REPO_ROOT / rel
        dst = ws / rel
        if dst.exists() or not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)


def run_medallion_bootstrap(
    workspace_dir: Path,
    patient_count: int = 1000,
    seed: int = 42,
) -> list[str]:
    """Exécute la chaîne déterministe complète hors ligne dans `workspace_dir`."""
    ws = Path(workspace_dir).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    _stage_static_assets_if_external(ws)

    # Pré-création des répertoires Medallion attendus par les sous-commandes CLI
    for sub in ("data/raw", "data/bronze", "data/silver", "data/quarantine", "docs/reports"):
        (ws / sub).mkdir(parents=True, exist_ok=True)

    commands: list[list[str]] = [
        ["generation", "run", "--count", str(patient_count), "--seed", str(seed)],
        ["generation", "dhis2-demo", "--offline", "--seed", str(seed)],
        ["degradation", "apply", "--rate", "0.15", "--seed", str(seed)],
        ["raw", "ingest"],
        ["bronze", "convert"],
        [
            "bronze",
            "profile",
            "--output",
            "docs/reports/profiling_bronze.md",
            "--format",
            "both",
        ],
        ["silver", "clean"],
        [
            "silver",
            "report",
            "--output",
            "docs/reports/profiling_silver.md",
            "--format",
            "both",
        ],
        ["matching", "run"],
        ["canonical", "transform"],
        ["terminology", "map"],
        ["fhir", "generate"],
        ["fhir", "validate"],
        ["omop", "init", "--target", "duckdb"],
        ["omop", "transform", "--target", "duckdb"],
        ["omop", "dqd", "--strict"],
        ["export-ai", "generate"],
        ["export-ai", "datasheet"],
    ]

    env = dict(os.environ)
    existing_py_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{REPO_ROOT}{os.pathsep}{existing_py_path}" if existing_py_path else str(REPO_ROOT)
    )
    env["TERM"] = "dumb"
    env["NO_COLOR"] = "1"
    env["COLUMNS"] = "120"

    executed_labels: list[str] = []
    for cmd_args in commands:
        label = "pipeline " + " ".join(cmd_args)
        proc = subprocess.run(
            [sys.executable, "-c", "from src.cli import app; app()", *cmd_args],
            cwd=str(ws),
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Échec de l'étape d'amorçage `{label}` (code {proc.returncode}) :\n"
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        executed_labels.append(label)

    return executed_labels
