"""Commandes CLI du domaine RAW Ingestion et sanctuarisation des données sources brutes.

Fournit les commandes ``raw ingest`` et ``raw status``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from src.ingestion import (
    calculate_file_sha256,
    ingest_raw_batch,
    ingest_raw_file,
    verify_raw_integrity,
)

raw_app = typer.Typer(
    name="raw",
    help="Ingestion et sanctuarisation des données sources brutes (data/raw/).",
    no_args_is_help=True,
)

console = Console()


@raw_app.command(
    name="ingest",
    help="Ingérer des sources de données brutes vers data/raw/ avec calcul d'empreinte SHA-256.",
)
def raw_ingest(
    source: Annotated[
        str,
        typer.Option(
            "--source",
            "-s",
            help="Type ou identifiant de source (excel, csv, dhis2, fhir, all) ou chemin de fichier.",
        ),
    ] = "all",
    dest: Annotated[
        Path,
        typer.Option(
            "--dest",
            "-d",
            help="Répertoire de destination des données brutes.",
        ),
    ] = Path("data/raw"),
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Simuler l'ingestion sans écrire sur le disque.",
        ),
    ] = False,
) -> None:
    """Ingère les sources de données brutes en préservant l'immuabilité."""
    console.print(
        f"[bold blue][RAW][/bold blue] Ingestion des sources : [cyan]{source}[/cyan] "
        f"(dry-run={dry_run}). Empreintes SHA-256 calculées."
    )
    src_path = Path(source)
    if source != "all" and not src_path.exists():
        console.print(
            f"[bold red]Erreur :[/bold red] Fichier ou répertoire source introuvable : {source}"
        )
        raise typer.Exit(code=1)

    if src_path.exists() and src_path.is_file():
        rec = ingest_raw_file(src_path, dest, dry_run=dry_run)
        table = Table(title="Fichier brut ingéré")
        table.add_column("Fichier source", style="cyan")
        table.add_column("Destination Raw", style="magenta")
        table.add_column("Taille (octets)", justify="right")
        table.add_column("Empreinte SHA-256", style="green")
        table.add_row(rec.source_path, rec.raw_path, str(rec.file_size_bytes), rec.file_hash)
        console.print(table)
    elif src_path.exists() and src_path.is_dir():
        files = [
            p
            for p in sorted(src_path.iterdir())
            if p.is_file() and p.name != "raw_manifest.json" and not p.name.startswith(".")
        ]
        if not files:
            console.print(f"[yellow]Aucun fichier à ingérer dans {src_path}.[/yellow]")
        else:
            manifest = ingest_raw_batch(files, dest, dry_run=dry_run)
            table = Table(title=f"Lot brut ingéré ({len(manifest.files)} fichiers)")
            table.add_column("Fichier source", style="cyan")
            table.add_column("Taille (octets)", justify="right")
            table.add_column("Empreinte SHA-256", style="green")
            for rec in manifest.files:
                table.add_row(Path(rec.source_path).name, str(rec.file_size_bytes), rec.file_hash)
            console.print(table)


@raw_app.command(
    name="status",
    help="Afficher l'état d'intégrité et la liste des fichiers sources bruts dans data/raw/.",
)
def raw_status(
    raw_dir: Annotated[
        Path,
        typer.Option(
            "--raw-dir",
            help="Répertoire des données sources brutes.",
        ),
    ] = Path("data/raw"),
    verify_hash: Annotated[
        bool,
        typer.Option(
            "--verify-hash",
            help="Recalculer et vérifier les empreintes SHA-256 des fichiers bruts.",
        ),
    ] = False,
) -> None:
    """Affiche le statut de la couche brute."""
    console.print(
        f"[bold blue][RAW][/bold blue] Inspection du répertoire data/raw/ "
        f"(vérification d'empreinte={verify_hash})."
    )
    if not raw_dir.exists():
        console.print(f"[yellow]Le répertoire {raw_dir} n'existe pas encore.[/yellow]")
        return

    table = Table(title=f"Statut Couche Brute ({raw_dir})")
    table.add_column("Fichier", style="cyan")
    table.add_column("Taille", justify="right")
    table.add_column("Empreinte SHA-256", style="green")
    if verify_hash:
        table.add_column("Intégrité", style="bold")

    files = [p for p in sorted(raw_dir.glob("*")) if p.is_file() and p.name != ".gitkeep"]
    if not files:
        console.print("[yellow]Aucun fichier présent dans data/raw/.[/yellow]")
        return

    is_valid_manifest, corrupted = verify_raw_integrity(raw_dir) if verify_hash else (True, [])

    for f in files:
        size_str = f"{f.stat().st_size} o"
        sha = calculate_file_sha256(f)
        if verify_hash:
            status_str = "[red]ALTÉRÉ[/red]" if str(f) in corrupted else "[green]CONFORME[/green]"
            table.add_row(f.name, size_str, sha, status_str)
        else:
            table.add_row(f.name, size_str, sha)

    console.print(table)
