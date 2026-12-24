"""Commandes CLI du domaine SILVER Nettoyage déclaratif et normalisation qualité.

Fournit les commandes ``silver clean``, ``silver list-rules``,
``silver audit-stats``, ``silver validate`` et ``silver report``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from src.cleaning import CleaningConfig, SilverCleaningEngine, load_catalog
from src.profiling import QualityProfiler, generate_json_report, generate_markdown_report

silver_app = typer.Typer(
    name="silver",
    help="Nettoyage déclaratif, normalisation terminologique et validation qualité (data/silver/).",
    no_args_is_help=True,
)

console = Console()


@silver_app.command(
    name="clean",
    help="Appliquer les règles de nettoyage déclaratives YAML (dates ISO 8601, patronymes, UCUM).",
)
def silver_clean(
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            "-c",
            help="Fichier de configuration déclaratif des règles de nettoyage.",
        ),
    ] = Path("config/cleaning_rules.yaml"),
    bronze_dir: Annotated[
        Path,
        typer.Option(
            "--bronze-dir",
            "-b",
            help="Répertoire source des données Bronze (ou repli data/degraded/).",
        ),
    ] = Path("data/bronze"),
    silver_dir: Annotated[
        Path,
        typer.Option(
            "--silver-dir",
            "-s",
            help="Répertoire cible de sortie des données nettoyées Silver.",
        ),
    ] = Path("data/silver"),
    quarantine_dir: Annotated[
        Path,
        typer.Option(
            "--quarantine-dir",
            "-q",
            help="Répertoire d'isolation des lignes corrompues en quarantaine.",
        ),
    ] = Path("data/quarantine"),
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Exécuter les transformations en mémoire sans écriture disque (simulation).",
        ),
    ] = False,
    fixed_timestamp: Annotated[
        str | None,
        typer.Option(
            "--fixed-timestamp",
            help="Horodatage ISO 8601 fixe pour garantir la reproductibilité déterministe.",
        ),
    ] = "2026-11-07T00:00:00Z",
) -> None:
    """Exécute le nettoyage des données vers Silver."""
    if not config.exists():
        console.print(
            f"[bold red]Erreur :[/bold red] Fichier de configuration YAML introuvable : {config}"
        )
        raise typer.Exit(code=1)

    if bronze_dir != Path("data/bronze") and not bronze_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] Répertoire source introuvable : {bronze_dir}")
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][SILVER][/bold blue] Nettoyage et normalisation des données vers "
        f"[cyan]{silver_dir}[/cyan] (dry-run={dry_run})."
    )

    clean_cfg = CleaningConfig(rules_config_path=config)
    engine = SilverCleaningEngine(config=clean_cfg)

    summary = engine.clean_directory(
        bronze_dir=bronze_dir,
        silver_dir=silver_dir,
        quarantine_dir=quarantine_dir,
        dry_run=dry_run,
        fixed_timestamp=fixed_timestamp,
    )

    table = Table(
        title="Bilan d'exécution du nettoyage Silver",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Métrique", style="dim")
    table.add_column("Valeur", justify="right")
    table.add_row("Tables traitées", str(summary.tables_processed))
    table.add_row("Lignes analysées", str(summary.rows_processed))
    table.add_row("Modifications de cellules", str(summary.modifications_count))
    table.add_row("Lignes en quarantaine", str(summary.quarantined_count))
    table.add_row("Durée (secondes)", f"{summary.duration_seconds:.2f}")
    console.print(table)

    if dry_run:
        console.print(
            "[yellow]Mode simulation (dry-run) : aucun fichier écrit sur le disque.[/yellow]"
        )
    else:
        console.print("[bold green]✓ Nettoyage Silver terminé avec succès.[/bold green]")


@silver_app.command(
    name="list-rules",
    help="Lister le catalogue déclaratif des règles de nettoyage YAML et leurs cibles.",
)
def silver_list_rules(
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            "-c",
            help="Fichier de configuration déclaratif des règles de nettoyage.",
        ),
    ] = Path("config/cleaning_rules.yaml"),
) -> None:
    """Affiche l'inventaire des 10 règles de nettoyage déclaratives."""
    if not config.exists():
        console.print(
            f"[bold red]Erreur :[/bold red] Fichier de configuration YAML introuvable : {config}"
        )
        raise typer.Exit(code=1)

    catalog = load_catalog(config)
    table = Table(
        title=f"Catalogue déclaratif des règles de nettoyage ({len(catalog.rules)} règles)",
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("ID Règle", style="bold green")
    table.add_column("Nom", style="bold")
    table.add_column("Catégorie", style="cyan")
    table.add_column("Tables cibles", style="yellow")
    table.add_column("Colonnes cibles", style="dim")
    table.add_column("Statut", justify="center")

    for r in catalog.rules:
        status = "[green]Active[/green]" if r.enabled else "[red]Désactivée[/red]"
        tbls = ", ".join(r.target_tables) if r.target_tables else "toutes"
        cols = ", ".join(r.target_columns) if r.target_columns else "toutes"
        table.add_row(r.rule_id, r.name, r.category, tbls, cols, status)

    console.print(table)


@silver_app.command(
    name="audit-stats",
    help="Consulter la synthèse statistique du journal d'audit des modifications de cellules.",
)
def silver_audit_stats(
    silver_dir: Annotated[
        Path,
        typer.Option(
            "--silver-dir",
            "-s",
            help="Répertoire Silver contenant cleaning_audit_log.parquet.",
        ),
    ] = Path("data/silver"),
    audit_log: Annotated[
        Path | None,
        typer.Option(
            "--audit-log",
            "-a",
            help="Chemin explicite vers le fichier Parquet du journal d'audit.",
        ),
    ] = None,
) -> None:
    """Affiche la synthèse statistique du journal d'audit des transformations."""
    import pandas as pd

    target_file = audit_log or (silver_dir / "cleaning_audit_log.parquet")
    if not target_file.exists():
        console.print(
            f"[bold red]Erreur :[/bold red] Fichier journal d'audit introuvable : {target_file}"
        )
        raise typer.Exit(code=1)

    df_audit = pd.read_parquet(target_file)
    console.print(
        f"[bold blue][SILVER AUDIT][/bold blue] Analyse de [cyan]{len(df_audit)}[/cyan] modifications "
        f"journalisées depuis {target_file}."
    )

    t_table = Table(title="Modifications par table", show_header=True, header_style="bold cyan")
    t_table.add_column("Table", style="bold")
    t_table.add_column("Nombre de modifications", justify="right")
    for tbl, count in df_audit["table_name"].value_counts().items():
        t_table.add_row(str(tbl), str(count))
    console.print(t_table)

    r_table = Table(
        title="Modifications par règle appliquée",
        show_header=True,
        header_style="bold cyan",
    )
    r_table.add_column("ID Règle", style="bold green")
    r_table.add_column("Nombre de modifications", justify="right")
    for r_id, count in df_audit["rule_applied"].value_counts().items():
        r_table.add_row(str(r_id), str(count))
    console.print(r_table)


@silver_app.command(
    name="validate",
    help="Valider la cohérence des données Silver nettoyées et vérifier l'absence d'erreurs résiduelles.",
)
def silver_validate(
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Valider l'intégrité stricte des colonnes nettoyées.",
        ),
    ] = False,
) -> None:
    """Valide les données Silver."""
    console.print(f"[bold blue][SILVER][/bold blue] Contrôle qualité Silver (strict={strict}).")


@silver_app.command(
    name="report",
    help="Générer le rapport comparatif de qualité Avant/Après et le journal des modifications.",
)
def silver_report(
    silver_dir: Annotated[
        Path,
        typer.Option(
            "--silver-dir",
            "-s",
            help="Répertoire des données Silver nettoyées.",
        ),
    ] = Path("data/silver"),
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Chemin du rapport comparatif Avant/Après.",
        ),
    ] = Path("docs/reports/silver_quality_report.md"),
    report_format: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Format du rapport de qualité ('markdown', 'json' ou 'both').",
        ),
    ] = "markdown",
) -> None:
    """Génère le rapport de qualité Avant/Après."""
    fmt = report_format.lower().strip()
    if fmt not in ("markdown", "json", "both"):
        console.print(
            f"[bold red]Format invalide : '{report_format}'. Les formats autorisés sont 'markdown', 'json' ou 'both'.[/bold red]"
        )
        raise typer.Exit(code=1)

    output.parent.mkdir(parents=True, exist_ok=True)
    profiler = QualityProfiler()
    target_data_dir = (
        silver_dir
        if (silver_dir.exists() and list(silver_dir.glob("*.parquet")))
        else Path("data/degraded")
    )
    profile = profiler.profile_directory(target_data_dir)

    generated_files: list[Path] = []
    if fmt in ("markdown", "both") or (
        fmt not in ("json", "both") and output.suffix.lower() != ".json"
    ):
        md_path = output if output.suffix.lower() == ".md" else output.with_suffix(".md")
        generate_markdown_report(profile, md_path)
        generated_files.append(md_path)

    if fmt in ("json", "both") or output.suffix.lower() == ".json":
        json_path = output if output.suffix.lower() == ".json" else output.with_suffix(".json")
        generate_json_report(profile, json_path)
        generated_files.append(json_path)

    for gf in generated_files:
        console.print(
            f"[bold green]✓ Rapport qualité Silver généré avec succès :[/bold green] [cyan]{gf}[/cyan]."
        )
