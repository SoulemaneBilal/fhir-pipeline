"""Commandes CLI du domaine CANONICAL Modélisation canonique pivot unifiée Pydantic v2.

Fournit les commandes ``canonical transform`` et ``canonical validate``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import pyarrow.parquet as pq
import typer
from rich.console import Console
from rich.table import Table

from src.canonical_model.aggregate import CanonicalAggregateIndicator
from src.canonical_model.condition import CanonicalCondition
from src.canonical_model.encounter import CanonicalEncounter
from src.canonical_model.facility import CanonicalFacility
from src.canonical_model.immunization import CanonicalImmunization
from src.canonical_model.medication import CanonicalMedication
from src.canonical_model.observation import CanonicalObservation
from src.canonical_model.patient import CanonicalPatient
from src.canonical_model.pipeline import run_canonical_pipeline
from src.canonical_model.pregnancy import CanonicalPregnancy

canonical_app = typer.Typer(
    name="canonical",
    help="Transformation et pivot vers le modèle canonique unifié Pydantic v2.",
    no_args_is_help=True,
)

console = Console()


@canonical_app.command(
    name="transform",
    help=(
        "Transformer les données Silver en entités métiers canoniques unifiées sous Pydantic v2 "
        "(Patient, Structure, Consultation, Diagnostic, Examen, Médicament, Vaccination, Grossesse, Indicateur)."
    ),
)
def canonical_transform(
    entity: Annotated[
        str,
        typer.Option(
            "--entity",
            "-e",
            help=(
                "Entité métier spécifique à transformer "
                "(patient, facility, encounter, condition, observation, "
                "medication, immunization, pregnancy, indicator, all)."
            ),
        ),
    ] = "all",
    silver_dir: Annotated[
        Path,
        typer.Option(
            "--silver-dir",
            help="Répertoire source des données Silver (data/silver/).",
        ),
    ] = Path("data/silver"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire de destination du Lakehouse canonique (data/canonical/).",
        ),
    ] = Path("data/canonical"),
    quarantine_dir: Annotated[
        Path,
        typer.Option(
            "--quarantine-dir",
            help="Répertoire d'isolation des enregistrements rejetés (data/quarantine/).",
        ),
    ] = Path("data/quarantine"),
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Mode simulation sans écriture sur disque.",
        ),
    ] = False,
) -> None:
    """Transforme les données Silver en entités canoniques Pydantic v2."""
    valid_entities = {
        "all",
        "patient",
        "patients",
        "facility",
        "facilities",
        "structure",
        "structures",
        "encounter",
        "encounters",
        "consultation",
        "consultations",
        "condition",
        "conditions",
        "diagnostic",
        "diagnostics",
        "observation",
        "observations",
        "examen",
        "examens",
        "medication",
        "medications",
        "prescription",
        "prescriptions",
        "medicament",
        "médicament",
        "immunization",
        "immunizations",
        "vaccination",
        "vaccinations",
        "pregnancy",
        "pregnancies",
        "grossesse",
        "grossesses",
        "indicator",
        "indicators",
        "aggregate",
        "aggregates",
        "indicateur",
        "indicateurs",
    }
    cleaned_entity = entity.strip().lower()
    if cleaned_entity not in valid_entities:
        console.print(
            f"[bold red]Erreur : Entité invalide '{entity}'.[/bold red] "
            "Choix possibles : patient, facility, encounter, condition, "
            "observation, medication, immunization, pregnancy, indicator, all."
        )
        raise typer.Exit(code=2)

    console.print(
        f"[bold blue][CANONICAL][/bold blue] Transformation vers le modèle pivot Pydantic (entités : [cyan]{entity}[/cyan])."
    )
    if dry_run:
        console.print(
            "[bold yellow]Mode simulation (--dry-run) : aucun fichier n'a été écrit sur le disque.[/bold yellow]"
        )

    result = run_canonical_pipeline(
        silver_dir=silver_dir,
        output_dir=output_dir,
        quarantine_dir=quarantine_dir,
        entity=entity,
        dry_run=dry_run,
    )

    table = Table(
        title="[CANONICAL] Bilan des Transformations Parquet",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Entité", style="cyan")
    table.add_column("Acceptés", justify="right", style="green")
    table.add_column("Quarantaine", justify="right", style="red")
    table.add_column("Total", justify="right", style="white")
    table.add_column("Destination", style="dim")

    for ent_name, counts in result.entity_counts.items():
        acc = counts.get("accepted", 0)
        quar = counts.get("quarantined", 0)
        dest_path = str(result.output_files.get(ent_name, "-")) if not dry_run else "(simulation)"
        table.add_row(ent_name, f"{acc:,}", f"{quar:,}", f"{acc + quar:,}", dest_path)

    console.print(table)
    console.print(
        f"[bold green]OK[/bold green] : Transformation terminée en [bold]{result.execution_time_seconds:.2f}s[/bold] "
        f"[green]{result.total_accepted:,} enregistrements validés[/green], "
        f"[yellow]{result.total_quarantined:,} en quarantaine[/yellow]."
    )
    if result.quarantine_file and not dry_run:
        console.print(f"[dim]Registre de quarantaine : {result.quarantine_file}[/dim]")


def _check_canonical_quarantine(quarantine_dir: Path) -> None:
    """Inspecte et affiche le bilan du registre de quarantaine canonique."""
    quarantine_parquet = quarantine_dir / "canonical_quarantine.parquet"
    if quarantine_parquet.exists():
        try:
            q_table = pq.read_table(quarantine_parquet)
            q_count = len(q_table)
            console.print(
                f"[bold blue][CANONICAL][/bold blue] Registre de quarantaine inspecté dans [cyan]{quarantine_dir}[/cyan] : "
                f"[yellow]{q_count} enregistrement(s) en quarantaine[/yellow] ({quarantine_parquet.name})."
            )
        except Exception as exc:
            console.print(
                f"[bold yellow][CANONICAL][/bold yellow] Erreur lecture quarantaine dans [cyan]{quarantine_dir}[/cyan] : {exc}"
            )
    else:
        console.print(
            f"[bold blue][CANONICAL][/bold blue] Aucun registre de quarantaine trouvé dans [cyan]{quarantine_dir}[/cyan] (0 rejet)."
        )


@canonical_app.command(
    name="validate",
    help=(
        "Valider les tables Parquet du modèle canonique contre les schémas stricts Pydantic v2 "
        "et inspecter les rejets en quarantaine."
    ),
)
def canonical_validate(
    canonical_dir: Annotated[
        Path,
        typer.Option(
            "--canonical-dir",
            help="Répertoire des tables Parquet du modèle canonique (data/canonical/).",
        ),
    ] = Path("data/canonical"),
    quarantine_dir: Annotated[
        Path,
        typer.Option(
            "--quarantine-dir",
            help="Répertoire d'isolation de la quarantaine (data/quarantine/).",
        ),
    ] = Path("data/quarantine"),
) -> None:
    """Valide les entités canoniques contre les schémas Pydantic v2."""
    console.print(
        f"[bold blue][CANONICAL][/bold blue] Validation Pydantic v2 du Lakehouse dans [cyan]{canonical_dir}[/cyan]."
    )

    mapping_model: dict[str, tuple[str, type[Any]]] = {
        "facility": ("Structure / Facility", CanonicalFacility),
        "patient": ("Patient", CanonicalPatient),
        "encounter": ("Consultation / Encounter", CanonicalEncounter),
        "condition": ("Diagnostic / Condition", CanonicalCondition),
        "observation": ("Examen / Observation", CanonicalObservation),
        "medication": ("Médicament / Prescription", CanonicalMedication),
        "immunization": ("Vaccination / Immunization", CanonicalImmunization),
        "pregnancy": ("Grossesse / Pregnancy", CanonicalPregnancy),
        "aggregate_indicator": ("Indicateur Agrégé / Aggregate", CanonicalAggregateIndicator),
        "indicator": ("Indicateur Agrégé / Aggregate", CanonicalAggregateIndicator),
    }

    if not canonical_dir.exists():
        console.print(
            f"[bold yellow][CANONICAL][/bold yellow] Répertoire canonique inexistant : [cyan]{canonical_dir}[/cyan]."
        )
        _check_canonical_quarantine(quarantine_dir)
        return

    parquet_files = sorted(canonical_dir.glob("*.parquet"))
    if not parquet_files:
        console.print(
            f"[bold yellow][CANONICAL][/bold yellow] Aucun fichier Parquet trouvé dans [cyan]{canonical_dir}[/cyan]."
        )
        _check_canonical_quarantine(quarantine_dir)
        return

    table = Table(
        title="[CANONICAL] Conformité des Tables du Lakehouse (Pydantic v2)",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Entité", style="cyan")
    table.add_column("Fichier Parquet", style="dim")
    table.add_column("Lignes Validées", justify="right", style="white")
    table.add_column("Statut Pydantic v2", justify="center")

    total_validated = 0
    total_errors = 0

    for parquet_path in parquet_files:
        stem = parquet_path.stem.lower()
        matched_label = None
        matched_cls = None
        for key, (label, cls) in mapping_model.items():
            if key in stem:
                matched_label = label
                matched_cls = cls
                break

        if matched_cls is None:
            continue

        try:
            arrow_table = pq.read_table(parquet_path)
            df = arrow_table.to_pandas()
            file_valid = 0
            file_errors = 0
            for _, row in df.iterrows():
                row_dict = row.dropna().to_dict()
                try:
                    matched_cls.model_validate(row_dict)
                    file_valid += 1
                except Exception:
                    file_errors += 1

            total_validated += file_valid
            total_errors += file_errors

            status = (
                "[green]CONFORME[/green]"
                if file_errors == 0
                else f"[red]NON CONFORME ({file_errors} err)[/red]"
            )
            table.add_row(matched_label, parquet_path.name, f"{file_valid:,}", status)
        except Exception as exc:
            table.add_row(
                matched_label or stem,
                parquet_path.name,
                "0",
                f"[red]ERREUR: {exc}[/red]",
            )

    console.print(table)
    console.print(
        f"[bold green]OK[/bold green] : Validation terminée [green]{total_validated:,} enregistrements conformes[/green], "
        f"[red]{total_errors} erreurs[/red]."
    )

    _check_canonical_quarantine(quarantine_dir)
