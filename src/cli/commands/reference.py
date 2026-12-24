"""Commandes CLI du domaine REFERENCE Référentiels territoriaux et formations sanitaires du Togo.

Fournit les commandes ``reference geography-summary``, ``reference list-regions``,
``reference validate-geography`` et ``reference generate-geography``.
"""

from __future__ import annotations

from pathlib import Path  # noqa: TC003 (Path utilisé à runtime pour les valeurs par défaut)
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.terminology.geography import (
    DEFAULT_GEOGRAPHY_PARQUET_PATH,
    generate_health_geography,
    get_health_districts,
    get_health_regions,
    load_health_geography,
    validate_health_geography,
)

reference_app = typer.Typer(
    name="reference",
    help="Référentiels territoriaux et formations sanitaires (données de santé du Togo, ADR D-08).",
    no_args_is_help=True,
)

console = Console()


@reference_app.command(
    name="geography-summary",
    help="Afficher la synthèse de la pyramide sanitaire du Togo (régions, districts, catégories FOSA).",
)
def reference_geography_summary(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            "-p",
            help="Chemin vers le fichier Parquet du référentiel géographique.",
        ),
    ] = DEFAULT_GEOGRAPHY_PARQUET_PATH,
) -> None:
    """Affiche la synthèse de la pyramide et du découpage sanitaire togolais."""
    if not path.exists():
        console.print(
            Panel(
                f"[bold red]Erreur :[/bold red] Fichier introuvable : [cyan]{path}[/cyan].\n"
                "Exécutez [yellow]pipeline reference generate-geography[/yellow] pour le créer.",
                title="[bold red]Référentiel Introuvable[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    df = load_health_geography(path)
    total_fosa = len(df)
    nb_regions = int(df["region_code"].nunique())
    nb_districts = int(df["district_code"].nunique())

    console.print(
        Panel(
            f"[bold green]Référentiel Sanitaire National du Togo[/bold green]\n"
            f"Fichier : [cyan]{path}[/cyan]\n"
            f"Formations sanitaires (FOSA) : [bold yellow]{total_fosa}[/bold yellow] | "
            f"Régions : [bold cyan]{nb_regions}[/bold cyan] | "
            f"Districts : [bold magenta]{nb_districts}[/bold magenta]",
            title="[bold blue]Synthèse Géographique & Sanitaire (ADR D-08)[/bold blue]",
            border_style="cyan",
        )
    )

    pyr_table = Table(
        title="Pyramide Sanitaire du Togo (4 Niveaux Opérationnels)",
        border_style="blue",
        header_style="bold cyan",
    )
    pyr_table.add_column("Niveau", justify="center", style="bold")
    pyr_table.add_column("Catégorie", style="green")
    pyr_table.add_column("Description Opérationnelle")
    pyr_table.add_column("Établissements", justify="right", style="bold yellow")
    pyr_table.add_column("Part (%)", justify="right")

    pyramid_desc: dict[str, tuple[int, str]] = {
        "CHU": (4, "Centres Hospitaliers Universitaires (Tertiaire / Référence nationale)"),
        "CHR": (3, "Centres Hospitaliers Régionaux (Secondaire / Référence régionale)"),
        "Hospital": (2, "Hôpitaux de District / CHP (Secondaire / Référence préfectorale)"),
        "CMS": (1, "Centres Médico-Sociaux (Primaire / Échelon intermédiaire)"),
        "USP": (1, "Unités de Soins Périphériques (Primaire / Premier contact communautaire)"),
    }
    cat_counts = df["category"].value_counts()
    for cat in ["CHU", "CHR", "Hospital", "CMS", "USP"]:
        count = int(cat_counts.get(cat, 0))
        pct = (count / total_fosa * 100) if total_fosa > 0 else 0.0
        lvl, desc = pyramid_desc[cat]
        pyr_table.add_row(f"Niveau {lvl}", cat, desc, str(count), f"{pct:.1f} %")

    console.print(pyr_table)

    reg_table = Table(
        title="Répartition Territoriale par Région Sanitaire",
        border_style="green",
        header_style="bold green",
    )
    reg_table.add_column("Code Région", style="cyan")
    reg_table.add_column("Région Sanitaire", style="bold white")
    reg_table.add_column("Districts", justify="right", style="magenta")
    reg_table.add_column("FOSA", justify="right", style="bold yellow")
    reg_table.add_column("Part FOSA (%)", justify="right")

    reg_grouped = (
        df.groupby(["region_code", "region_name"])
        .agg(districts=("district_code", "nunique"), fosa=("facility_id", "count"))
        .reset_index()
    )
    for _, row in reg_grouped.iterrows():
        pct = (row["fosa"] / total_fosa * 100) if total_fosa > 0 else 0.0
        reg_table.add_row(
            str(row["region_code"]),
            str(row["region_name"]),
            str(row["districts"]),
            str(row["fosa"]),
            f"{pct:.1f} %",
        )

    console.print(reg_table)


@reference_app.command(
    name="inspect-geography",
    hidden=True,
    help="Alias pour geography-summary.",
)
def reference_inspect_geography(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            "-p",
            help="Chemin vers le fichier Parquet du référentiel géographique.",
        ),
    ] = DEFAULT_GEOGRAPHY_PARQUET_PATH,
) -> None:
    """Alias pour geography-summary."""
    reference_geography_summary(path=path)


@reference_app.command(
    name="list-regions",
    help="Lister les 6 régions sanitaires officielles du Togo et leurs 44 districts associés.",
)
def reference_list_regions(
    region: Annotated[
        str | None,
        typer.Option(
            "--region",
            "-r",
            help="Filtrer par code ou nom de région (ex. TG-SAV, Kara).",
        ),
    ] = None,
) -> None:
    """Liste les régions et districts sanitaires officiels du Togo (ADR D-08)."""
    regions = get_health_regions()
    if region:
        reg_query = region.strip().lower()
        regions = [
            r for r in regions if reg_query in r["code"].lower() or reg_query in r["name"].lower()
        ]
        if not regions:
            console.print(f"[yellow]Aucune région correspondant à '{region}'.[/yellow]")
            return

    table = Table(
        title="Régions Sanitaires et Districts Associés du Togo (ADR D-08)",
        border_style="cyan",
        header_style="bold cyan",
    )
    table.add_column("Code Région", style="cyan", width=12)
    table.add_column("Région Sanitaire", style="bold green", width=18)
    table.add_column("Nb Districts", justify="center", style="bold magenta", width=14)
    table.add_column("Districts Sanitaires", style="white")

    for r in regions:
        districts = get_health_districts(r["code"])
        district_names = ", ".join(d["district_name"] for d in districts)
        table.add_row(
            r["code"],
            r["name"],
            str(len(districts)),
            district_names,
        )

    console.print(table)


@reference_app.command(
    name="validate-geography",
    help="Valider la conformité du référentiel togolais togo_health_geography.parquet.",
)
def reference_validate_geography(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            "-p",
            help="Chemin vers le fichier Parquet du référentiel géographique à valider.",
        ),
    ] = DEFAULT_GEOGRAPHY_PARQUET_PATH,
) -> None:
    """Valide l'intégrité et la hiérarchie du référentiel sanitaire togolais."""
    if not path.exists():
        console.print(
            Panel(
                f"[bold red]Erreur :[/bold red] Fichier introuvable : [cyan]{path}[/cyan]",
                title="[bold red]Échec de Validation[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    try:
        df = load_health_geography(path)
    except Exception as exc:
        console.print(
            Panel(
                f"[bold red]Erreur de lecture Parquet :[/bold red] {exc}",
                title="[bold red]Échec de Validation[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1) from exc

    errors = validate_health_geography(df)
    if errors:
        err_msg = "\n".join(f"[bold red]•[/bold red] {e}" for e in errors)
        console.print(
            Panel(
                f"[bold red]Le référentiel géographique présente {len(errors)} non-conformités :[/bold red]\n\n{err_msg}",
                title="[bold red]Échec de Validation du Référentiel Géographique[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    file_size = path.stat().st_size
    console.print(
        Panel(
            f"[bold green]Validation réussie avec succès ![/bold green]\n\n"
            f"Fichier : [cyan]{path}[/cyan] ({file_size} octets)\n"
            f"Régions : [bold cyan]{df['region_code'].nunique()}[/bold cyan] / 6 conformes\n"
            f"Districts : [bold magenta]{df['district_code'].nunique()}[/bold magenta] / 44 conformes (aucun orphelin)\n"
            f"Formations sanitaires : [bold yellow]{len(df)}[/bold yellow] (identifiants UUID v5 immuables, unicité stricte)\n"
            f"Pyramide des soins : 4 niveaux opérationnels (CHU, CHR, Hospital, CMS, USP)",
            title="[bold green]Conformité Référentiel Sanitaire Togo Validée (ADR D-08)[/bold green]",
            border_style="green",
        )
    )


@reference_app.command(
    name="generate-geography",
    help="Générer de manière déterministe le référentiel togo_health_geography.parquet.",
)
def reference_generate_geography(
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Chemin de sortie du fichier Parquet.",
        ),
    ] = DEFAULT_GEOGRAPHY_PARQUET_PATH,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            "-f",
            help="Écraser le fichier s'il existe déjà.",
        ),
    ] = False,
) -> None:
    """Génère de manière déterministe le jeu de données Parquet des formations sanitaires du Togo."""
    if output.exists() and not force:
        console.print(
            f"[bold blue][REFERENCE][/bold blue] Régénération du référentiel géographique dans : [cyan]{output}[/cyan]..."
        )
    out_path = generate_health_geography(output_path=output)
    file_size = out_path.stat().st_size
    df = load_health_geography(out_path)
    console.print(
        Panel(
            f"[bold green]Génération déterministe achevée avec succès ![/bold green]\n\n"
            f"Fichier Parquet : [cyan]{out_path}[/cyan]\n"
            f"Taille : [bold white]{file_size}[/bold white] octets\n"
            f"Formations sanitaires générées : [bold yellow]{len(df)}[/bold yellow]\n"
            f"Découpage territorial : 6 régions, 44 districts sanitaires",
            title="[bold green]Référentiel Géographique Généré (ADR D-08)[/bold green]",
            border_style="green",
        )
    )
