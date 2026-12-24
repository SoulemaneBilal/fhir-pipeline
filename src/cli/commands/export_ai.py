"""Commandes CLI du domaine EXPORT-AI Export des jeux de données d'apprentissage pour l'IA.

Fournit les commandes ``export-ai generate`` et ``export-ai datasheet``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

export_ai_app = typer.Typer(
    name="export-ai",
    help="Export des jeux de données d'apprentissage Parquet pour l'IA et Datasheet éthique.",
    no_args_is_help=True,
)

console = Console()


@export_ai_app.command(
    name="generate",
    help="Générer les tables Parquet pour l'IA avec pseudonymisation salée et validation Pandera.",
)
def export_ai_generate(
    export_format: Annotated[
        str,
        typer.Option(
            "--format",
            help="Format de sortie principal (parquet [prioritaire], csv [miroir], both).",
        ),
    ] = "parquet",
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Dossier de destination des exports d'apprentissage.",
        ),
    ] = Path("data/gold/ai"),
    duckdb_path: Annotated[
        Path,
        typer.Option(
            "--duckdb-path",
            help="Chemin de la base DuckDB OMOP CDM 5.4 source.",
        ),
    ] = Path("data/gold/omop/omop_cdm.duckdb"),
    config_path: Annotated[
        Path,
        typer.Option(
            "--config",
            help="Fichier YAML des règles d'export IA et pseudonymisation.",
        ),
    ] = Path("config/ai_export_rules.yaml"),
    with_csv_mirror: Annotated[
        bool,
        typer.Option(
            "--with-csv-mirror/--no-csv-mirror",
            help="Générer le miroir CSV des tables dénormalisées en plus du Parquet.",
        ),
    ] = True,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Valide Pandera et l'audit anti-fuite sans écrire de fichiers sur disque.",
        ),
    ] = False,
) -> None:
    """Génère les exports pour l'entraînement d'IA avec contrats Pandera et audit VAL-005."""
    from src.export_ai.builder import generate_ai_exports
    from src.export_ai.pseudonymizer import DirectIdentifierLeakError

    console.print(
        f"[bold blue][EXPORT-AI][/bold blue] Génération des tables analytiques IA "
        f"(format=[cyan]{export_format}[/cyan], miroir_csv=[cyan]{with_csv_mirror}[/cyan], "
        f"destination=[cyan]{output_dir}[/cyan])..."
    )

    try:
        summary = generate_ai_exports(
            duckdb_path=duckdb_path,
            output_dir=output_dir,
            config_path=config_path,
            export_format=export_format,
            with_csv_mirror=with_csv_mirror,
            dry_run=dry_run,
        )
    except (FileNotFoundError, ValueError, DirectIdentifierLeakError) as exc:
        console.print(f"[bold red]Erreur Export IA :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    tbl = Table(title="Tables Analytiques IA Exportées (Étape 17)")
    tbl.add_column("Table", style="cyan")
    tbl.add_column("Catégorie")
    tbl.add_column("Lignes", justify="right")
    tbl.add_column("Colonnes", justify="right")
    tbl.add_column("Pandera", justify="center", style="bold green")
    tbl.add_column("Fichiers")
    for art in summary.artifacts:
        files_str = []
        if art.parquet_path is not None:
            files_str.append("Parquet")
        if art.csv_path is not None:
            files_str.append("CSV")
        if summary.dry_run:
            files_str.append("dry-run")
        tbl.add_row(
            art.table_name,
            art.category,
            str(art.row_count),
            str(art.column_count),
            "PASS" if art.pandera_validated else "FAIL",
            " + ".join(files_str),
        )
    console.print(tbl)

    priv = summary.privacy_audit
    if priv is not None:
        console.print(
            Panel(
                f"Validation Pandera strict=True : [bold green]{len(summary.artifacts)}/{len(summary.artifacts)} PASS[/bold green]\n"
                f"Audit zéro identifiant direct : [bold green]{'CONFORME (0 fuite)' if priv.passed else 'ECHEC'}[/bold green] "
                f"({priv.tables_scanned} tables, {priv.columns_scanned} colonnes scannées)\n"
                f"k-anonymat empirique (gender, age_group, region) : "
                f"[bold]k_min={priv.min_k_anonymity_qi}[/bold], médiane={priv.median_k_anonymity_qi:.1f}\n"
                f"Source du sel HMAC-SHA256 (VAL-005) : [cyan]{summary.salt_source}[/cyan]\n"
                f"Manifeste : [cyan]{summary.manifest_path or '(dry-run)'}[/cyan]",
                title="[bold green]Synthèse Export IA & Confidentialité (Étape 17)[/bold green]",
                border_style="green",
            )
        )


@export_ai_app.command(
    name="datasheet",
    help="Générer la Fiche de Données (Datasheet for Datasets) documentant les biais, distributions et limites.",
)
def export_ai_datasheet(
    output_path: Annotated[
        Path,
        typer.Option(
            "--output",
            help="Chemin du document Datasheet for Datasets.",
        ),
    ] = Path("data/gold/ai/DATASHEET.md"),
    ai_dir: Annotated[
        Path,
        typer.Option(
            "--ai-dir",
            help="Répertoire contenant les exports IA Parquet générés.",
        ),
    ] = Path("data/gold/ai"),
    docs_copy: Annotated[
        Path | None,
        typer.Option(
            "--docs-copy",
            help="Copie versionnée de la Datasheet dans docs/reports/ (vide pour désactiver).",
        ),
    ] = Path("docs/reports/ai_datasheet.md"),
    dqd_json: Annotated[
        Path,
        typer.Option(
            "--dqd-json",
            help="Chemin du rapport JSON DQD OMOP (Étape 16) à référencer.",
        ),
    ] = Path("docs/reports/omop_dqd/dqd_results.json"),
) -> None:
    """Génère la fiche de données éthique et technique (Gebru et al.)."""
    from src.export_ai.datasheet import generate_ai_datasheet

    try:
        out_p, copied_p = generate_ai_datasheet(
            ai_dir=ai_dir,
            output_path=output_path,
            docs_copy_path=docs_copy,
            dqd_json_path=dqd_json,
        )
    except FileNotFoundError as exc:
        console.print(f"[bold red]Erreur Datasheet IA :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    extra = f" et copie versionnée dans [cyan]{copied_p}[/cyan]" if copied_p else ""
    console.print(
        f"[bold green][EXPORT-AI][/bold green] Datasheet éthique publiée : [cyan]{out_p}[/cyan]{extra}."
    )
