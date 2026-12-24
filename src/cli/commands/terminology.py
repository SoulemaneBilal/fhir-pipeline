"""Commandes CLI du domaine TERMINOLOGY Normalisation et alignement terminologique.

Fournit les commandes ``terminology map``, ``terminology fetch-athena``,
``terminology export-conceptmaps``, ``terminology list-pathologies``,
``terminology validate-vocabularies``, ``terminology inspect-sample``
et ``terminology inspect-mock``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.terminology import (
    export_terminology_fhir_resources,
    fetch_athena_vocabularies,
    run_terminology_mapping_pipeline,
    validate_athena_cache,
)
from src.terminology.pathologies import (
    DEFAULT_VOCAB_PARQUET_PATH,
    get_priority_pathologies,
    load_sample_vocabularies,
    validate_sample_vocabularies,
)

terminology_app = typer.Typer(
    name="terminology",
    help="Normalisation et alignement terminologique (CIM-10, LOINC, SNOMED CT, Athena).",
    no_args_is_help=True,
)

console = Console()


@terminology_app.command(
    name="map",
    help="Mapper les libellés cliniques textuels vers les terminologies standard avec calcul de similarité RapidFuzz.",
)
def terminology_map(
    threshold: Annotated[
        float,
        typer.Option(
            "--threshold",
            help="Seuil de similarité textuelle minimale RapidFuzz (défaut: 85.0%).",
        ),
    ] = 85.0,
    canonical_dir: Annotated[
        Path,
        typer.Option(
            "--canonical-dir",
            help="Répertoire des tables Parquet du modèle canonique (data/canonical/).",
        ),
    ] = Path("data/canonical"),
    vocab_path: Annotated[
        Path,
        typer.Option(
            "--vocab-path",
            help="Chemin du catalogue Parquet de vocabulaires standardisés.",
        ),
    ] = DEFAULT_VOCAB_PARQUET_PATH,
    output_path: Annotated[
        Path,
        typer.Option(
            "--output-path",
            help="Chemin de sortie du fichier Parquet d'alignements terminologiques.",
        ),
    ] = Path("data/canonical/terminology_mappings.parquet"),
    report_dir: Annotated[
        Path,
        typer.Option(
            "--report-dir",
            help="Répertoire de génération des rapports d'alignement (.md et .json).",
        ),
    ] = Path("docs/reports"),
    domain: Annotated[
        str | None,
        typer.Option(
            "--domain",
            "-d",
            help="Filtrer par domaine OMOP (ex. Condition, Measurement, Drug).",
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Mode simulation sans écriture sur le disque.",
        ),
    ] = False,
) -> None:
    """Exécute l'alignement terminologique à 3 niveaux (Exact -> RapidFuzz -> Revue humaine)."""
    console.print(
        f"[bold blue][TERMINOLOGY][/bold blue] Alignement terminologique à 3 niveaux "
        f"(seuil RapidFuzz={threshold:.1f}%, dry-run={dry_run})."
    )
    report = run_terminology_mapping_pipeline(
        canonical_dir=canonical_dir,
        vocab_path=vocab_path,
        output_parquet=output_path,
        report_dir=report_dir,
        threshold=threshold,
        domain_filter=domain,
        dry_run=dry_run,
    )

    dom_table = Table(
        title=f"Synthèse des Taux de Mapping par Domaine (Seuil={report.threshold:.1f}%)",
        header_style="bold cyan",
    )
    dom_table.add_column("Domaine", style="bold green", no_wrap=True)
    dom_table.add_column("Termes", justify="right", no_wrap=True)
    dom_table.add_column("Exact", justify="right", no_wrap=True)
    dom_table.add_column("RapidFuzz", justify="right", no_wrap=True)
    dom_table.add_column("Revue", justify="right", no_wrap=True)
    dom_table.add_column("Taux", justify="right", style="bold yellow", no_wrap=True)
    dom_table.add_column("Statuts", justify="right", no_wrap=True)

    for d_name, m in report.domains.items():
        dom_table.add_row(
            d_name,
            str(m.total_terms),
            f"{m.exact_count} ({m.exact_rate_pct:.1f}%)",
            str(m.approximate_count),
            str(m.manual_review_count),
            f"{m.mapping_rate_pct:.1f}%",
            f"{m.validated_count} validé / {m.to_review_count} à revoir",
        )
    console.print(dom_table)

    for d_name, m in report.domains.items():
        console.print(
            f"  • Domaine [bold cyan]{d_name}[/bold cyan] : {m.mapped_count}/{m.total_terms} mappés "
            f"({m.mapping_rate_pct:.1f}%) {m.validated_count} validé, {m.to_review_count} à revoir"
        )

    sample_table = Table(
        title="Échantillon Audité de Correspondances Terminologiques",
        header_style="bold magenta",
    )
    sample_table.add_column("Domaine", style="cyan")
    sample_table.add_column("Code Source", style="dim")
    sample_table.add_column("Libellé Source")
    sample_table.add_column("Code Cible", style="bold green")
    sample_table.add_column("Vocab", style="yellow")
    sample_table.add_column("Niveau")
    sample_table.add_column("Score", justify="right")
    sample_table.add_column("Statut", style="bold")

    for rec in report.audited_sample[:15]:
        sample_table.add_row(
            rec.domain,
            rec.source_code or "-",
            rec.source_term[:38],
            rec.target_code or "None",
            rec.target_vocabulary_id or "-",
            rec.mapping_level.value,
            f"{rec.similarity_score:.1f}%",
            rec.status.value,
        )
    console.print(sample_table)

    console.print(
        f"[bold green]✓ Bilan global :[/bold green] {report.total_terms} termes "
        f"({report.overall_mapping_rate_pct:.1f}% mappés, {len(report.manual_review_items)} en revue manuelle)."
    )


@terminology_app.command(
    name="fetch-athena",
    help="Télécharger ou matérialiser les vocabulaires OHDSI Athena dans data/terminology_cache/ (ADR D-09).",
)
def terminology_fetch_athena(
    cache_dir: Annotated[
        Path,
        typer.Option(
            "--cache-dir",
            help="Répertoire local de cache pour les tables Athena (exclu de git).",
        ),
    ] = Path("data/terminology_cache"),
    vocab_path: Annotated[
        Path,
        typer.Option(
            "--vocab-path",
            help="Chemin du fichier Parquet mock pour la matérialisation hors-ligne.",
        ),
    ] = DEFAULT_VOCAB_PARQUET_PATH,
    archive_path: Annotated[
        Path | None,
        typer.Option(
            "--archive-path",
            help="Chemin optionnel d'une archive ZIP ou répertoire CSV OHDSI Athena local.",
        ),
    ] = None,
    source_url: Annotated[
        str | None,
        typer.Option(
            "--source-url",
            help="URL externe optionnelle du bundle OHDSI Athena.",
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Simuler la matérialisation du cache Athena sans écriture disque.",
        ),
    ] = False,
) -> None:
    """Matérialise et valide le cache local OHDSI Athena (ADR D-09)."""
    console.print(
        f"[bold blue][TERMINOLOGY][/bold blue] Préparation du cache des vocabulaires Athena vers : "
        f"[cyan]{cache_dir}[/cyan] (ADR D-09, dry-run={dry_run})."
    )
    res = fetch_athena_vocabularies(
        cache_dir=cache_dir,
        vocab_path=vocab_path,
        archive_path=archive_path,
        source_url=source_url,
        dry_run=dry_run,
    )

    t = Table(title=f"Cache Local OHDSI Athena ({res.mode})", header_style="bold cyan")
    t.add_column("Table OMOP", style="cyan")
    t.add_column("Enregistrements", justify="right", style="bold green")
    for tbl_name, count in res.tables_written.items():
        t.add_row(tbl_name, str(count))
    console.print(t)

    if not dry_run:
        errs = validate_athena_cache(cache_dir)
        if errs:
            console.print(f"[bold red]Erreurs d'intégrité du cache Athena : {errs}[/bold red]")
            raise typer.Exit(code=1)
        console.print(
            f"[bold green]✓ Cache Athena matérialisé et vérifié (SHA-256 conforme) :[/bold green] "
            f"[cyan]{res.manifest_path}[/cyan]"
        )


@terminology_app.command(
    name="export-conceptmaps",
    help="Exporter les tables d'alignement sous forme de ressources ConceptMap et ValueSet FHIR R4.",
)
def terminology_export_conceptmaps(
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire de sortie des ConceptMaps FHIR R4.",
        ),
    ] = Path("terminology/conceptmaps"),
    valuesets_dir: Annotated[
        Path,
        typer.Option(
            "--valuesets-dir",
            help="Répertoire de sortie des ValueSets FHIR R4 en français (fr-TG).",
        ),
    ] = Path("terminology/valuesets"),
    vocab_path: Annotated[
        Path,
        typer.Option(
            "--vocab-path",
            help="Chemin du catalogue Parquet de vocabulaires standardisés.",
        ),
    ] = DEFAULT_VOCAB_PARQUET_PATH,
    mappings_path: Annotated[
        Path | None,
        typer.Option(
            "--mappings-path",
            help="Chemin optionnel de la table Parquet d'alignements terminologiques.",
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Simuler l'export des ConceptMaps et ValueSets sans écriture disque.",
        ),
    ] = False,
) -> None:
    """Exporte et valide les ConceptMaps et ValueSets FHIR R4 en français (`fr-TG`)."""
    console.print(
        f"[bold blue][TERMINOLOGY][/bold blue] Exportation des ConceptMaps FHIR R4 dans : "
        f"[cyan]{output_dir}[/cyan] et ValueSets dans : [cyan]{valuesets_dir}[/cyan] (dry-run={dry_run})."
    )
    exported = export_terminology_fhir_resources(
        output_dir=output_dir,
        valuesets_dir=valuesets_dir,
        vocab_path=vocab_path,
        mappings_path=mappings_path,
        dry_run=dry_run,
    )

    table = Table(
        title="Ressources Terminologiques FHIR R4 Validées (fr-TG)",
        header_style="bold cyan",
    )
    table.add_column("Type FHIR", style="bold magenta")
    table.add_column("Fichier JSON", style="cyan")
    for p in exported["concept_maps"]:
        table.add_row("ConceptMap", str(p))
    for p in exported["value_sets"]:
        table.add_row("ValueSet", str(p))
    console.print(table)
    console.print(
        f"[bold green]✓ {len(exported['concept_maps'])} ConceptMaps et "
        f"{len(exported['value_sets'])} ValueSets R4 validés.[/bold green]"
    )


@terminology_app.command(
    name="list-pathologies",
    help="Lister les 9 pathologies prioritaires togolaises et leurs correspondances terminologiques.",
)
def terminology_list_pathologies(
    category: Annotated[
        str | None,
        typer.Option(
            "--category",
            "-c",
            help="Filtrer par code ou libellé de pathologie (ex. Malaria, HTA, Diabète).",
        ),
    ] = None,
) -> None:
    """Affiche le catalogue des pathologies prioritaires togolaises et leurs correspondances."""
    catalog = get_priority_pathologies()
    if category:
        cat_query = category.strip().lower()
        catalog = {
            k: v
            for k, v in catalog.items()
            if cat_query in k.lower() or cat_query in v.get("name_fr", "").lower()
        }
        if not catalog:
            console.print(f"[yellow]Aucune pathologie correspondant à '{category}'.[/yellow]")
            return

    table = Table(
        title="Catalogue des Pathologies Prioritaires du Togo (VAL-002, PROJECT.md)",
        border_style="blue",
        header_style="bold cyan",
    )
    table.add_column("Code", style="cyan", width=12)
    table.add_column("Pathologie (Français)", style="bold green", width=26)
    table.add_column("Catégorie", style="white", width=24)
    table.add_column("CIM-10 (ICD-10)", style="yellow", width=16)
    table.add_column("SNOMED CT", style="magenta", width=16)
    table.add_column("LOINC", style="blue", width=16)
    table.add_column("ATC (Médicaments)", style="green", width=16)

    for code, item in catalog.items():
        name_fr = item.get("name_fr", code)
        cat_name = item.get("category", "")
        icd_codes = ", ".join(x["code"] for x in item.get("icd10", []))
        snomed_codes = ", ".join(x["code"] for x in item.get("snomed", []))
        loinc_codes = ", ".join(x["code"] for x in item.get("loinc", []))
        atc_codes = ", ".join(x["code"] for x in item.get("atc", []))

        table.add_row(
            code,
            name_fr,
            cat_name,
            icd_codes or "-",
            snomed_codes or "-",
            loinc_codes or "-",
            atc_codes or "-",
        )

    console.print(table)


@terminology_app.command(
    name="validate-vocabularies",
    help="Valider la conformité du catalogue terminologique sample_vocabularies.parquet (ADR D-09).",
)
def terminology_validate_vocabularies(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            "-p",
            help="Chemin vers le fichier Parquet mock terminologique à valider.",
        ),
    ] = DEFAULT_VOCAB_PARQUET_PATH,
) -> None:
    """Valide l'intégrité, le schéma et la taille (< 1 Mo) du mock terminologique."""
    if not path.exists():
        console.print(
            Panel(
                f"[bold red]Erreur :[/bold red] Fichier mock introuvable : [cyan]{path}[/cyan]",
                title="[bold red]Échec de Validation Vocabulaires[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    file_size = path.stat().st_size
    if file_size >= 1_000_000:
        console.print(
            Panel(
                f"[bold red]VIOLATION ADR D-09 :[/bold red] La taille du fichier ({file_size} octets) "
                f"dépasse la limite autorisée de 1 000 000 octets (1 Mo).",
                title="[bold red]Échec de Validation Vocabulaires[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    errors = validate_sample_vocabularies(path)
    if errors:
        err_msg = "\n".join(f"[bold red]•[/bold red] {e}" for e in errors)
        console.print(
            Panel(
                f"[bold red]Le catalogue mock présente {len(errors)} non-conformités :[/bold red]\n\n{err_msg}",
                title="[bold red]Échec de Validation du Catalogue Mock[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    df = load_sample_vocabularies(path)
    domains_str = ", ".join(sorted(str(d) for d in df["domain_id"].unique()))
    vocabs_str = ", ".join(sorted(str(v) for v in df["vocabulary_id"].unique()))
    console.print(
        Panel(
            f"[bold green]Validation réussie avec succès ![/bold green]\n\n"
            f"Fichier : [cyan]{path}[/cyan] ({file_size} octets < 1 Mo, conforme ADR D-09)\n"
            f"Concepts standardisés : [bold yellow]{len(df)}[/bold yellow] concepts\n"
            f"Domaines OMOP couverts : [bold cyan]{domains_str}[/bold cyan]\n"
            f"Vocabulaires pivots : [bold magenta]{vocabs_str}[/bold magenta]\n"
            f"Pathologies prioritaires couvertes : 9 pathologies officielles + PEV",
            title="[bold green]Conformité Mock Terminologique Validée (ADR D-09, VAL-002)[/bold green]",
            border_style="green",
        )
    )


@terminology_app.command(
    name="inspect-sample",
    help="Inspecter la distribution des concepts du mock terminologique par domaine et vocabulaire.",
)
def terminology_inspect_sample(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            "-p",
            help="Chemin vers le fichier Parquet mock terminologique.",
        ),
    ] = DEFAULT_VOCAB_PARQUET_PATH,
) -> None:
    """Inspecte et affiche les statistiques des concepts du catalogue mock terminologique."""
    if not path.exists():
        console.print(
            Panel(
                f"[bold red]Erreur :[/bold red] Fichier mock introuvable : [cyan]{path}[/cyan]",
                title="[bold red]Erreur d'Inspection Mock[/bold red]",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)

    df = load_sample_vocabularies(path)
    file_size = path.stat().st_size
    total_concepts = len(df)

    console.print(
        Panel(
            f"Fichier mock : [cyan]{path}[/cyan] ({file_size} octets)\n"
            f"Nombre total de concepts OMOP CDM 5.4 : [bold yellow]{total_concepts}[/bold yellow]",
            title="[bold blue]Inspection du Catalogue Mock Terminologique (ADR D-09)[/bold blue]",
            border_style="cyan",
        )
    )

    # Table 1: Par Domaine OMOP
    dom_table = Table(
        title="Distribution par Domaine OMOP CDM 5.4",
        border_style="blue",
        header_style="bold cyan",
    )
    dom_table.add_column("Domaine OMOP", style="bold green")
    dom_table.add_column("Nombre de Concepts", justify="right", style="bold yellow")
    dom_table.add_column("Part (%)", justify="right")

    for dom, count in df["domain_id"].value_counts().items():
        pct = (count / total_concepts * 100) if total_concepts > 0 else 0.0
        dom_table.add_row(str(dom), str(count), f"{pct:.1f} %")

    console.print(dom_table)

    # Table 2: Par Vocabulaire Pivot
    voc_table = Table(
        title="Distribution par Vocabulaire Standard Pivot",
        border_style="magenta",
        header_style="bold magenta",
    )
    voc_table.add_column("Vocabulaire", style="bold cyan")
    voc_table.add_column("Nombre de Concepts", justify="right", style="bold yellow")
    voc_table.add_column("Part (%)", justify="right")

    for voc, count in df["vocabulary_id"].value_counts().items():
        pct = (count / total_concepts * 100) if total_concepts > 0 else 0.0
        voc_table.add_row(str(voc), str(count), f"{pct:.1f} %")

    console.print(voc_table)


@terminology_app.command(
    name="inspect-mock",
    hidden=True,
    help="Alias pour inspect-sample.",
)
def terminology_inspect_mock(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            "-p",
            help="Chemin vers le fichier Parquet mock terminologique.",
        ),
    ] = DEFAULT_VOCAB_PARQUET_PATH,
) -> None:
    """Alias pour inspect-sample."""
    terminology_inspect_sample(path=path)
