"""Commandes CLI du domaine REPORT Rapport consolidé Avant / Après de bout en bout.

Fournit la commande ``report before-after``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

report_app = typer.Typer(
    name="report",
    help="Génération automatisée du rapport comparatif avant/après de qualité des données du pipeline (Étape 18).",
    no_args_is_help=True,
)

console = Console()


@report_app.command(
    name="before-after",
    help="Générer le rapport consolidé avant/après (qualité, récupération, rejets, terminologie, Splink).",
)
def report_before_after(
    workspace_dir: Annotated[
        Path,
        typer.Option(
            "--workspace-dir",
            help="Répertoire racine de l'espace de travail du pipeline.",
        ),
    ] = Path("."),
    output_dir: Annotated[
        Path | None,
        typer.Option(
            "--output-dir",
            help="Répertoire de publication des rapports (.md et .json). Défaut : <workspace>/docs/reports.",
        ),
    ] = None,
    auto_bootstrap: Annotated[
        bool,
        typer.Option(
            "--auto-bootstrap/--no-auto-bootstrap",
            help="Exécuter automatiquement toute la chaîne déterministe hors ligne si data/ est vide.",
        ),
    ] = True,
    from_clean: Annotated[
        bool,
        typer.Option(
            "--from-clean",
            help="Forcer la régénération intégrale de toutes les couches Medallion avant le rapport.",
        ),
    ] = False,
    patients: Annotated[
        int,
        typer.Option(
            "--patients",
            help="Taille de la cohorte synthétique utilisée si l'amorçage est déclenché.",
        ),
    ] = 1000,
    seed: Annotated[
        int,
        typer.Option(
            "--seed",
            help="Graine pseudo-aléatoire déterministe en cas d'amorçage.",
        ),
    ] = 42,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Calcule toutes les métriques sans écrire les fichiers sur disque.",
        ),
    ] = False,
) -> None:
    """Régénère le rapport comparatif Avant/Après (en une commande même sur dépôt propre)."""
    from src.reporting import generate_before_after_report

    console.print(
        f"[bold blue][REPORT][/bold blue] Génération du Rapport Avant/Après "
        f"(workspace=[cyan]{workspace_dir}[/cyan], auto_bootstrap=[cyan]{auto_bootstrap}[/cyan], "
        f"from_clean=[cyan]{from_clean}[/cyan])..."
    )

    try:
        report, md_path, json_path = generate_before_after_report(
            workspace_dir=workspace_dir,
            output_dir=output_dir,
            auto_bootstrap=auto_bootstrap,
            from_clean=from_clean,
            patient_count=patients,
            seed=seed,
            dry_run=dry_run,
        )
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        console.print(f"[bold red]Erreur Rapport Avant/Après :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    q = report.quality
    rec = report.recovery
    rej = report.rejections
    term = report.terminology
    mpi = report.patient_matching

    dtbl = Table(title="Comparaison Qualité 6 Dimensions : Avant (Bronze) vs Après (Silver)")
    dtbl.add_column("Dimension", style="cyan")
    dtbl.add_column("Avant (Bronze)", justify="right")
    dtbl.add_column("Après (Silver)", justify="right", style="bold green")
    dtbl.add_column("Delta", justify="right", style="bold")
    for d in q.dimensions:
        sign = "+" if d.delta_pct >= 0 else ""
        dtbl.add_row(
            d.label_fr,
            f"{d.bronze_score:.2f}%",
            f"{d.silver_score:.2f}%",
            f"{sign}{d.delta_pct:.2f} pts",
        )
    sign_all = "+" if q.delta_overall_pct >= 0 else ""
    dtbl.add_row(
        "[bold]SCORE GLOBAL[/bold]",
        f"[bold]{q.bronze_overall_score:.2f}%[/bold]",
        f"[bold green]{q.silver_overall_score:.2f}%[/bold green]",
        f"[bold]{sign_all}{q.delta_overall_pct:.2f} pts[/bold]",
    )
    console.print(dtbl)

    console.print(
        Panel(
            f"Amorçage dépôt propre : [bold]{'OUI (' + str(report.bootstrap_commands_executed) + ' étapes)' if report.bootstrapped_from_clean else 'NON (artefacts existants)'}[/bold]\n"
            f"Nettoyage Silver : [bold]{q.total_cells_cleaned}[/bold] cellules réparées ({q.issues_resolved} anomalies résolues)\n"
            f"Rapprochement MPI Splink : [bold]{mpi.silver_input_records} -> {mpi.mpi_master_patients}[/bold] patients "
            f"(Précision={mpi.precision_pct:.2f}%, Rappel={mpi.recall_pct:.2f}%, [bold green]F1={mpi.f1_score_pct:.2f}%[/bold green])\n"
            f"Récupération vs Vérité Terrain : [bold green]{rec.overall_recovery_rate_pct:.2f}%[/bold green] clinique "
            f"({rec.overall_accounted_rate_pct:.2f}% réconcilié) | DHIS2 : [bold green]{rec.dhis2_recovery_rate_pct:.2f}%[/bold green] ({rec.dhis2_recovered_count}/{rec.dhis2_truth_count})\n"
            f"Quarantaines expliquées : [bold]{rej.total_rejected}[/bold] rejet(s) tracé(s) sans perte silencieuse\n"
            f"Mapping terminologique : [bold]{term.overall_mapping_rate_pct:.2f}%[/bold] mappé | OMOP concept 0 : [bold green]{term.overall_omop_concept_zero_rate_pct:.2f}%[/bold green]\n"
            f"Couches Gold : FHIR={q.fhir_valid_rate_pct:.2f}% | OMOP DQD ajusté={q.omop_dqd_adjusted_pass_rate_pct:.2f}% | "
            f"Pandera IA={q.ai_pandera_tables_passed}/{q.ai_pandera_tables_total} PASS ({q.ai_direct_identifier_leaks} fuite ID)\n"
            f"Fichiers publiés : [cyan]{md_path or '(dry-run)'}[/cyan] et [cyan]{json_path or '(dry-run)'}[/cyan]",
            title="[bold green]Synthèse Rapport Avant / Après (Étape 18)[/bold green]",
            border_style="green",
        )
    )
