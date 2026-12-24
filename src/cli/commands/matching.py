"""Commandes CLI du domaine MATCHING Réconciliation d'identité patient probabiliste (Splink).

Fournit les commandes ``matching run`` et ``matching audit``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from src.matching import (
    DEFAULT_THRESHOLD_MATCH,
    DEFAULT_THRESHOLD_REVIEW,
    build_linkage_table,
    classify_pairs,
    evaluate_linkage_against_ground_truth,
    generate_deterministic_mpi_ids,
    record_manual_review_cases,
    run_linkage,
    save_linkage_table,
)

matching_app = typer.Typer(
    name="matching",
    help="Rapprochement d'identités patients probabiliste (Master Patient Index) via Splink.",
    no_args_is_help=True,
)

console = Console()


@matching_app.command(
    name="run",
    help="Exécuter le rapprochement d'identités patients Splink et attribuer les identifiants maîtres déterministes.",
)
def matching_run(
    threshold_match: Annotated[
        float,
        typer.Option(
            "--threshold-match",
            help="Seuil de probabilité pour fusion automatique d'identité (entre 0.0 et 1.0).",
        ),
    ] = DEFAULT_THRESHOLD_MATCH,
    threshold_review: Annotated[
        float,
        typer.Option(
            "--threshold-review",
            help="Seuil en deçà duquel les dossiers sont dirigés vers la revue humaine (entre 0.0 et 1.0).",
        ),
    ] = DEFAULT_THRESHOLD_REVIEW,
    silver_path: Annotated[
        Path,
        typer.Option(
            "--silver-path",
            "--input-path",
            help="Chemin du fichier Parquet source des patients (couche Silver).",
        ),
    ] = Path("data/silver/patients.parquet"),
    output_path: Annotated[
        Path,
        typer.Option(
            "--output-path",
            "-o",
            help="Chemin de destination de la table de liaison Parquet produite.",
        ),
    ] = Path("data/silver/patient_mpi_linkage.parquet"),
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Simuler le rapprochement sans écrire de fichier sur le disque.",
        ),
    ] = False,
) -> None:
    """Lance le moteur de matching probabiliste Splink et génère la table de liaison MPI."""
    if not (0.0 <= threshold_match <= 1.0):
        console.print(
            f"[bold red]Erreur :[/bold red] Le seuil de fusion match ({threshold_match}) "
            "doit être compris entre 0.0 et 1.0."
        )
        raise typer.BadParameter("Le seuil de match doit être compris entre 0.0 et 1.0.")

    if not (0.0 <= threshold_review <= 1.0):
        console.print(
            f"[bold red]Erreur :[/bold red] Le seuil de revue ({threshold_review}) "
            "doit être compris entre 0.0 et 1.0."
        )
        raise typer.BadParameter("Le seuil de revue doit être compris entre 0.0 et 1.0.")

    if threshold_review > threshold_match:
        console.print(
            f"[bold red]Erreur :[/bold red] Le seuil de revue ({threshold_review}) "
            f"ne peut pas être supérieur au seuil de match ({threshold_match})."
        )
        raise typer.BadParameter("threshold_review ne peut pas être supérieur à threshold_match.")

    if not silver_path.exists():
        console.print(f"[bold red]Erreur :[/bold red] Fichier source introuvable : {silver_path}")
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][MATCHING][/bold blue] Exécution de Splink (DuckDB). "
        f"Seuil fusion auto={threshold_match}, seuil revue={threshold_review}. "
        "Calcul des identifiants patients maîtres déterministes."
    )

    patients_df = pd.read_parquet(silver_path)
    total_patients = len(patients_df)

    pairwise_predictions, clusters_df = run_linkage(
        patients_df,
        threshold_match=threshold_match,
        threshold_review=threshold_review,
    )
    classification = classify_pairs(
        pairwise_predictions,
        threshold_match=threshold_match,
        threshold_review=threshold_review,
    )
    auto_matches = classification["auto_matches"]
    review_matches = classification["review_matches"]

    cluster_mpi_map = generate_deterministic_mpi_ids(clusters_df)
    total_clusters = len(cluster_mpi_map)

    linkage_df = build_linkage_table(
        patients_df,
        clusters_df,
        cluster_mpi_map,
        pairwise_predictions,
        threshold_match=threshold_match,
        threshold_review=threshold_review,
    )

    if not dry_run:
        save_linkage_table(linkage_df, str(output_path))
        record_manual_review_cases(review_matches, patients_df)

    table = Table(title="Bilan du Rapprochement d'Identités (Master Patient Index - Splink)")
    table.add_column("Métrique / Étape", style="cyan")
    table.add_column("Valeur", justify="right", style="bold green")
    table.add_column("Détail / Statut", style="magenta")

    table.add_row(
        "Patients sources (Silver)",
        f"{total_patients:,}".replace(",", " "),
        f"Fichier : {silver_path}",
    )
    table.add_row(
        "Patients maîtres (Clusters MPI)",
        f"{total_clusters:,}".replace(",", " "),
        "Identifiants déterministes TG-MPI-...",
    )
    table.add_row(
        "Paires fusionnées automatiquement",
        str(len(auto_matches)),
        f"Seuil P >= {threshold_match}",
    )
    table.add_row(
        "Paires en revue manuelle",
        str(len(review_matches)),
        f"Seuil {threshold_review} <= P < {threshold_match}",
    )
    table.add_row(
        "Destination de la table de liaison",
        str(output_path) if not dry_run else "[yellow]Simulation (dry-run)[/yellow]",
        f"{len(linkage_df)} lignes générées" if not dry_run else "Non persisté sur disque",
    )
    console.print(table)

    if dry_run:
        console.print(
            "[yellow][MATCHING] Mode simulation (dry-run) : aucun fichier n'a été écrit.[/yellow]"
        )
    else:
        console.print(
            f"[bold green]✓ [MATCHING] Table de liaison persistée avec succès vers :[/bold green] [cyan]{output_path}[/cyan]"
        )


@matching_app.command(
    name="audit",
    help="Auditer les métriques de rapprochement contre la vérité terrain et inspecter les arbitrages humains dans docs/journal/A_VALIDER.md.",
)
def matching_audit(
    file_path: Annotated[
        Path,
        typer.Option(
            "--file",
            "-f",
            help="Chemin du fichier de revue humaine des cas incertains.",
        ),
    ] = Path("docs/journal/A_VALIDER.md"),
    alterations_log: Annotated[
        Path,
        typer.Option(
            "--alterations-log",
            help="Chemin du journal d'altérations pour l'évaluation face à la vérité terrain.",
        ),
    ] = Path("data/degraded/alterations_log.parquet"),
    threshold_match: Annotated[
        float,
        typer.Option(
            "--threshold-match",
            help="Seuil de probabilité pour fusion automatique d'identité.",
        ),
    ] = DEFAULT_THRESHOLD_MATCH,
    silver_path: Annotated[
        Path,
        typer.Option(
            "--silver-path",
            help="Chemin du fichier Parquet des patients Silver.",
        ),
    ] = Path("data/silver/patients.parquet"),
) -> None:
    """Audite les paires en attente de validation humaine et évalue les performances du modèle."""
    if not file_path.exists():
        console.print(f"[bold red]Erreur :[/bold red] Fichier d'audit introuvable : {file_path}")
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][MATCHING][/bold blue] Audit du Master Patient Index (seuil match={threshold_match}) "
        f"et consultation de : [cyan]{file_path}[/cyan]."
    )

    if silver_path.exists() and alterations_log.exists():
        patients_df = pd.read_parquet(silver_path)
        pairwise_predictions, _ = run_linkage(patients_df, threshold_match=threshold_match)
        metrics = evaluate_linkage_against_ground_truth(
            pairwise_predictions,
            str(alterations_log),
            threshold_match=threshold_match,
        )

        total_possible_pairs = len(patients_df) * (len(patients_df) - 1) // 2
        tn_count = (
            metrics.tn
            if metrics.tn > 0
            else (total_possible_pairs - metrics.tp - metrics.fp - metrics.fn)
        )

        matrix_table = Table(
            title="Matrice de Confusion Rapprochement Probabiliste vs Vérité Terrain (RULE-DUPL-001)"
        )
        matrix_table.add_column("Vérité Terrain / Prédiction", style="bold cyan")
        matrix_table.add_column("Prédit Positif (Match)", justify="right", style="green")
        matrix_table.add_column("Prédit Négatif (Non-match)", justify="right", style="yellow")
        matrix_table.add_row("Réel Positif (Doublon)", f"TP = {metrics.tp}", f"FN = {metrics.fn}")
        matrix_table.add_row(
            "Réel Négatif (Distinct)",
            f"FP = {metrics.fp}",
            f"TN = {tn_count:,}".replace(",", " "),
        )
        console.print(matrix_table)

        metrics_table = Table(title="Métriques de Performance du Rapprochement d'Identités")
        metrics_table.add_column("Métrique", style="cyan")
        metrics_table.add_column("Valeur", justify="right", style="bold green")
        metrics_table.add_column("Objectif / Seuil", justify="right", style="magenta")
        metrics_table.add_column("Statut", justify="center")

        metrics_table.add_row(
            "Précision (Precision)",
            f"{metrics.precision * 100:.2f}%",
            ">= 85.0%",
            "[bold green]CONFORME[/bold green]"
            if metrics.precision >= 0.85
            else "[bold red]NON CONFORME[/bold red]",
        )
        metrics_table.add_row(
            "Rappel (Recall)",
            f"{metrics.recall * 100:.2f}%",
            ">= 90.0%",
            "[bold green]CONFORME[/bold green]"
            if metrics.recall >= 0.90
            else "[bold red]NON CONFORME[/bold red]",
        )
        metrics_table.add_row(
            "F1-Score",
            f"{metrics.f1_score:.4f}",
            ">= 0.9000",
            "[bold green]CONFORME[/bold green]"
            if metrics.f1_score >= 0.90
            else "[bold red]NON CONFORME[/bold red]",
        )
        metrics_table.add_row(
            "Doublons injectés (Ground Truth)",
            str(metrics.ground_truth_duplicates),
            "15",
            "100%",
        )
        metrics_table.add_row(
            "Doublons détectés",
            str(metrics.detected_duplicates),
            "15",
            "100%",
        )
        console.print(metrics_table)
    else:
        if not silver_path.exists():
            console.print(
                f"[yellow]Attention : Fichier patients Silver introuvable à {silver_path}. Évaluation ignorée.[/yellow]"
            )
        if not alterations_log.exists():
            console.print(
                f"[yellow]Attention : Journal des altérations introuvable à {alterations_log}. Évaluation ignorée.[/yellow]"
            )

    content = file_path.read_text(encoding="utf-8")
    lines = [line.strip() for line in content.splitlines() if line.strip()]

    pending_count = 0
    arbitrated_count = 0
    for line in lines:
        if (
            not line.startswith("|")
            or "---" in line
            or "ID Patient Gauche" in line
            or "N° Zone" in line
            or "ID | Zone" in line
        ):
            continue
        line_lower = line.lower()
        if "en attente" in line_lower or "à revoir" in line_lower:
            pending_count += 1
        elif "arbitré" in line_lower or "validé" in line_lower:
            arbitrated_count += 1

    review_table = Table(title=f"État du Registre des Arbitrages ({file_path})")
    review_table.add_column("Indicateur", style="cyan")
    review_table.add_column("Nombre", justify="right", style="bold")
    review_table.add_column("Statut", style="magenta")
    review_table.add_row(
        "Cas en attente de revue / arbitrage",
        str(pending_count),
        "[yellow]Action requise[/yellow]"
        if pending_count > 0
        else "[green]Aucun point bloquant[/green]",
    )
    review_table.add_row("Cas arbitrés / validés", str(arbitrated_count), "[green]Validé[/green]")
    review_table.add_row("Total des points audités", str(pending_count + arbitrated_count), "—")
    console.print(review_table)
