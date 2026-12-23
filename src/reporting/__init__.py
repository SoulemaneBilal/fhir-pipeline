"""Package de génération automatisée du Rapport Avant / Après (Étape 18).

Permet de régénérer en une seule commande (`pipeline report before-after`) le
bilan complet comparant qualité initiale et finale, taux de récupération, rejets
par cause, mapping terminologique et performance Splink, y compris à partir d'un
dépôt fraîchement cloné (`data/` vide).
"""

from __future__ import annotations

from pathlib import Path

from src.reporting.bootstrap import missing_pipeline_artifacts, run_medallion_bootstrap
from src.reporting.collector import collect_before_after_report
from src.reporting.renderer import (
    BEFORE_AFTER_JSON_FILENAME,
    BEFORE_AFTER_MD_FILENAME,
    render_before_after_markdown,
    write_before_after_reports,
)
from src.reporting.schemas import BeforeAfterReport

DEFAULT_WORKSPACE_DIR: Path = Path(".")
DEFAULT_REPORT_OUTPUT_DIR: Path = Path("docs/reports")


def generate_before_after_report(
    workspace_dir: Path = DEFAULT_WORKSPACE_DIR,
    output_dir: Path | None = None,
    *,
    auto_bootstrap: bool = True,
    from_clean: bool = False,
    patient_count: int = 1000,
    seed: int = 42,
    dry_run: bool = False,
) -> tuple[BeforeAfterReport, Path | None, Path | None]:
    """Génère le Rapport Avant / Après, avec amorçage automatique si le dépôt est vierge."""
    ws = Path(workspace_dir).resolve()
    target_out = (
        Path(output_dir).resolve() if output_dir is not None else (ws / DEFAULT_REPORT_OUTPUT_DIR)
    )

    missing = missing_pipeline_artifacts(ws)
    bootstrapped = False
    executed_cmds: list[str] = []

    if from_clean or missing:
        if not from_clean and not auto_bootstrap:
            raise FileNotFoundError(
                "Artefacts amont manquants pour le rapport avant/après (activez "
                f"`--auto-bootstrap` ou `--from-clean`) : {missing}"
            )
        executed_cmds = run_medallion_bootstrap(
            workspace_dir=ws,
            patient_count=patient_count,
            seed=seed,
        )
        bootstrapped = True

    report = collect_before_after_report(
        ws,
        bootstrapped_from_clean=bootstrapped,
        bootstrap_commands_executed=len(executed_cmds),
    )

    if dry_run:
        return report, None, None

    md_path, json_path = write_before_after_reports(report, target_out)
    return report, md_path, json_path


__all__ = [
    "BEFORE_AFTER_JSON_FILENAME",
    "BEFORE_AFTER_MD_FILENAME",
    "DEFAULT_REPORT_OUTPUT_DIR",
    "DEFAULT_WORKSPACE_DIR",
    "BeforeAfterReport",
    "collect_before_after_report",
    "generate_before_after_report",
    "missing_pipeline_artifacts",
    "render_before_after_markdown",
    "run_medallion_bootstrap",
    "write_before_after_reports",
]
