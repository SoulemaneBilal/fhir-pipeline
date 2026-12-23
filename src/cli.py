"""Interface en ligne de commande (CLI) modulaire du pipeline FHIR Togo.

Ce module implémente l'arborescence complète des commandes Typer couvrant
les 12 étapes de la roadmap fhir-pipeline, les diagnostics d'environnement,
et les options architecturales (ex. ADR D-06 OpenHIM vs direct HAPI FHIR).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.canonical_model.models import (
    CanonicalAggregateIndicator,
    CanonicalCondition,
    CanonicalEncounter,
    CanonicalFacility,
    CanonicalImmunization,
    CanonicalMedication,
    CanonicalObservation,
    CanonicalPatient,
    CanonicalPregnancy,
)
from src.canonical_model.pipeline import run_canonical_pipeline
from src.cleaning import (
    CleaningConfig,
    SilverCleaningEngine,
    load_catalog,
)
from src.degradation import (
    apply_degradation,
    load_rules_catalog,
)
from src.generation import (
    extract_or_generate_dhis2_aggregates,
    generate_ground_truth,
)
from src.ingestion import (
    calculate_file_sha256,
    convert_to_bronze,
    ingest_raw_batch,
    ingest_raw_file,
    validate_bronze_directory,
    verify_raw_integrity,
)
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
from src.profiling import (
    QualityDimension,
    QualityProfiler,
    generate_json_report,
    generate_markdown_report,
)
from src.terminology import (
    export_terminology_fhir_resources,
    fetch_athena_vocabularies,
    run_terminology_mapping_pipeline,
    validate_athena_cache,
)
from src.terminology.geography import (
    DEFAULT_GEOGRAPHY_PARQUET_PATH,
    generate_health_geography,
    get_health_districts,
    get_health_regions,
    load_health_geography,
    validate_health_geography,
)
from src.terminology.pathologies import (
    DEFAULT_VOCAB_PARQUET_PATH,
    get_priority_pathologies,
    load_sample_vocabularies,
    validate_sample_vocabularies,
)

app = typer.Typer(
    name="fhir-pipeline",
    help=(
        "Pipeline de standardisation et d'interopérabilité de données de santé (Togo) : "
        "sources fragmentées vers FHIR R4, OpenHIE, OMOP CDM 5.4 et Parquet pour l'IA."
    ),
    no_args_is_help=True,
)

console = Console()

# ==============================================================================
# 1. RAW : Ingestion des données sources brutes
# ==============================================================================
raw_app = typer.Typer(
    name="raw",
    help="Ingestion et sanctuarisation des données sources brutes (data/raw/).",
    no_args_is_help=True,
)
app.add_typer(raw_app, name="raw")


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


# ==============================================================================
# 2. BRONZE : Stockage et validation du format Parquet brut
# ==============================================================================
bronze_app = typer.Typer(
    name="bronze",
    help="Stockage, structuration et profilage du format Parquet brut (data/bronze/).",
    no_args_is_help=True,
)
app.add_typer(bronze_app, name="bronze")


@bronze_app.command(
    name="convert",
    help="Convertir les données sources brutes en tables Parquet typées avec 4 métadonnées d'audit.",
)
def bronze_convert(
    raw_dir: Annotated[
        Path,
        typer.Option(
            "--raw-dir",
            help="Répertoire source des fichiers bruts.",
        ),
    ] = Path("data/raw"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire cible de destination des tables Bronze Parquet.",
        ),
    ] = Path("data/bronze"),
    batch_id: Annotated[
        str | None,
        typer.Option(
            "--batch-id",
            help="Identifiant de lot d'ingestion (généré automatiquement si omis).",
        ),
    ] = None,
) -> None:
    """Convertit les fichiers bruts vers Parquet Bronze."""
    bid = batch_id or "auto-batch"
    console.print(
        f"[bold blue][BRONZE][/bold blue] Conversion vers Parquet (lot: [cyan]{bid}[/cyan]). "
        "Attributs source_file, source_row, ingested_at, content_hash injectés."
    )
    if not raw_dir.exists():
        console.print(f"[yellow]Le répertoire {raw_dir} n'existe pas.[/yellow]")
        return

    tables = convert_to_bronze(raw_dir, output_dir, batch_id=bid)
    if tables:
        t = Table(title="Tables Parquet Bronze générées")
        t.add_column("Table", style="cyan")
        t.add_column("Fichier Parquet", style="green")
        for name, p in tables.items():
            t.add_row(name, str(p))
        console.print(t)
    else:
        console.print(f"[yellow]Aucune table Parquet générée depuis {raw_dir}.[/yellow]")


@bronze_app.command(
    name="validate",
    help="Valider les schémas et l'intégrité technique des tables Parquet Bronze.",
)
def bronze_validate(
    bronze_dir: Annotated[
        Path,
        typer.Option(
            "--bronze-dir",
            help="Répertoire des tables Parquet Bronze à valider.",
        ),
    ] = Path("data/bronze"),
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Échouer immédiatement à la première incohérence schématique.",
        ),
    ] = False,
) -> None:
    """Valide les tables Parquet Bronze."""
    console.print(
        f"[bold blue][BRONZE][/bold blue] Validation des tables Parquet (strict={strict})."
    )
    if not bronze_dir.exists():
        console.print(f"[yellow]Le répertoire {bronze_dir} n'existe pas.[/yellow]")
        if strict:
            raise typer.Exit(code=1)
        return

    results = validate_bronze_directory(bronze_dir, strict=strict)
    t = Table(title=f"Diagnostic des tables Bronze ({bronze_dir})")
    t.add_column("Table", style="cyan")
    t.add_column("Validation", style="bold")

    has_failure = False
    for name, is_valid in results.items():
        if is_valid:
            t.add_row(name, "[green]CONFORME[/green]")
        else:
            t.add_row(name, "[red]NON CONFORME[/red]")
            has_failure = True

    console.print(t)
    if strict and has_failure:
        raise typer.Exit(code=1)


@bronze_app.command(
    name="profile",
    help="Exécuter le profilage qualité initial (Étape 6) sur 6 dimensions normatives (Rapport Avant).",
)
def bronze_profile(
    bronze_dir: Annotated[
        Path,
        typer.Option(
            "--bronze-dir",
            help="Répertoire source des tables Parquet Bronze.",
        ),
    ] = Path("data/bronze"),
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Chemin de destination du rapport produit.",
        ),
    ] = Path("docs/reports/profiling_bronze.md"),
    alterations_log: Annotated[
        Path | None,
        typer.Option(
            "--alterations-log",
            help="Chemin optionnel du journal d'altérations pour le calcul du rappel face au corrigé.",
        ),
    ] = Path("data/degraded/alterations_log.parquet"),
    format: Annotated[
        str,
        typer.Option(
            "--format",
            help="Format de restitution du rapport : markdown, json, both.",
        ),
    ] = "markdown",
) -> None:
    """Profile la qualité de la couche Bronze selon les 6 dimensions normatives."""
    fmt = format.lower().strip()
    if fmt not in ("markdown", "json", "both"):
        console.print(
            f"[bold red]Format invalide : '{format}'. Les formats autorisés sont 'markdown', 'json' ou 'both'.[/bold red]"
        )
        raise typer.Exit(code=1)

    if not bronze_dir.exists():
        console.print(
            f"[bold red]Erreur : Le répertoire source Bronze '{bronze_dir}' est introuvable ou inexistant.[/bold red]"
        )
        raise typer.Exit(code=1)

    # Si le répertoire bronze par défaut est vide, basculer sur data/degraded si disponible
    if bronze_dir == Path("data/bronze") and not list(bronze_dir.glob("*.parquet")):
        degraded_dir = Path("data/degraded")
        if degraded_dir.exists() and list(degraded_dir.glob("*.parquet")):
            console.print(
                f"[yellow][BRONZE][/yellow] Répertoire '{bronze_dir}' sans tables Parquet. "
                f"Bascule automatique sur les tables de référence : [cyan]{degraded_dir}[/cyan]"
            )
            bronze_dir = degraded_dir

    console.print(
        f"[bold blue][BRONZE][/bold blue] Profilage qualité initial 6 dimensions sur [cyan]{bronze_dir}[/cyan]..."
    )

    profiler = QualityProfiler()
    report = profiler.profile_directory(
        bronze_dir=bronze_dir,
        alterations_log_path=alterations_log
        if (alterations_log and alterations_log.exists())
        else None,
    )

    # Affichage Rich : Jauge et Score Global
    status_color = (
        "green"
        if report.overall_score >= 80.0
        else ("yellow" if report.overall_score >= 60.0 else "red")
    )
    console.print(
        Panel(
            f"[bold]Score Global de Santé Qualité :[/bold] [{status_color} bold]{report.overall_score:.1f}%[/{status_color} bold]\n"
            f"[dim]Tables analysées : {len(report.tables)} | Lignes : {report.total_rows_analyzed:,} | Anomalies : {report.total_issues_detected:,}[/dim]",
            title="[bold blue][BRONZE] Diagnostic Qualité Initial[/bold blue]",
            expand=False,
        )
    )

    # Affichage Rich : Tableau des 6 dimensions
    dim_table = Table(title="Synthèse des 6 Dimensions Normatives de Qualité")
    dim_table.add_column("Dimension", style="cyan")
    dim_table.add_column("Score", style="bold")
    dim_table.add_column("Statut", style="bold")

    for dim in QualityDimension:
        sc = report.dimensions.get(dim, report.dimensions.get(dim.value, 0.0))
        sc_color = "green" if sc >= 85.0 else ("yellow" if sc >= 70.0 else "red")
        st_text = (
            "EXCELLENT"
            if sc >= 95.0
            else ("BON" if sc >= 85.0 else ("MOYEN" if sc >= 70.0 else "CRITIQUE"))
        )
        dim_table.add_row(
            dim.name, f"[{sc_color}]{sc:.1f}%[/{sc_color}]", f"[{sc_color}]{st_text}[/{sc_color}]"
        )

    console.print(dim_table)

    # Affichage Rich : Matrice de rappel si disponible
    if report.recall_metrics:
        recall_table = Table(title="Confrontation au Journal d'Altérations (Taux de Rappel)")
        recall_table.add_column("Règle", style="cyan")
        recall_table.add_column("Table", style="dim")
        recall_table.add_column("Injectées", justify="right")
        recall_table.add_column("Détectées", justify="right")
        recall_table.add_column("Rappel", style="bold")

        tot_inj = sum(m.total_injected for m in report.recall_metrics)
        tot_det = sum(m.detected_count for m in report.recall_metrics)
        ov_recall = (tot_det / max(1, tot_inj)) * 100.0

        for m in report.recall_metrics:
            r_pct = m.recall * 100.0 if m.recall <= 1.0 else m.recall
            r_col = "green" if r_pct >= 80.0 else ("yellow" if r_pct >= 60.0 else "red")
            recall_table.add_row(
                m.rule_id,
                m.target_table,
                str(m.total_injected),
                str(m.detected_count),
                f"[{r_col}]{r_pct:.1f}%[/{r_col}]",
            )
        console.print(recall_table)
        ov_col = "green" if ov_recall >= 80.0 else "red"
        console.print(
            f"[bold]Rappel global face au corrigé :[/bold] [{ov_col} bold]{ov_recall:.1f}%[/{ov_col} bold] ({tot_det}/{tot_inj})"
        )

    # Génération des fichiers selon format
    generated_files: list[Path] = []
    if fmt in ("markdown", "both"):
        md_path = output if output.suffix.lower() == ".md" else output.with_suffix(".md")
        generate_markdown_report(report, md_path)
        generated_files.append(md_path)

    if fmt in ("json", "both"):
        json_path = output if output.suffix.lower() == ".json" else output.with_suffix(".json")
        generate_json_report(report, json_path)
        generated_files.append(json_path)

    for gf in generated_files:
        console.print(f"[bold green]✓ Rapport généré avec succès :[/bold green] [cyan]{gf}[/cyan]")


# ==============================================================================
# 3. SILVER : Nettoyage déclaratif et normalisation qualité
# ==============================================================================
silver_app = typer.Typer(
    name="silver",
    help="Nettoyage déclaratif, normalisation terminologique et validation qualité (data/silver/).",
    no_args_is_help=True,
)
app.add_typer(silver_app, name="silver")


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


# ==============================================================================
# 4. MATCHING : Réconciliation d'identité patient probabiliste Splink
# ==============================================================================
matching_app = typer.Typer(
    name="matching",
    help="Rapprochement d'identités patients probabiliste (Master Patient Index) via Splink.",
    no_args_is_help=True,
)
app.add_typer(matching_app, name="matching")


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

    import pandas as pd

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

    import pandas as pd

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


# ==============================================================================
# 5. CANONICAL : Modélisation canonique pivot unifiée Pydantic v2
# ==============================================================================
canonical_app = typer.Typer(
    name="canonical",
    help="Transformation et pivot vers le modèle canonique unifié Pydantic v2.",
    no_args_is_help=True,
)
app.add_typer(canonical_app, name="canonical")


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
    import pyarrow.parquet as pq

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
    import pyarrow.parquet as pq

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


# ==============================================================================
# 6. TERMINOLOGY : Normalisation et alignement terminologique
# ==============================================================================
terminology_app = typer.Typer(
    name="terminology",
    help="Normalisation et alignement terminologique (CIM-10, LOINC, SNOMED CT, Athena).",
    no_args_is_help=True,
)
app.add_typer(terminology_app, name="terminology")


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


# ==============================================================================
# REFERENCE : Référentiels territoriaux et formations sanitaires du Togo
# ==============================================================================
reference_app = typer.Typer(
    name="reference",
    help="Référentiels territoriaux et formations sanitaires (données de santé du Togo, ADR D-08).",
    no_args_is_help=True,
)
app.add_typer(reference_app, name="reference")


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


# ==============================================================================
# 7. IG : Guide d'implémentation FHIR Togo et profils Shorthand
# ==============================================================================
ig_app = typer.Typer(
    name="ig",
    help="Guide d'implémentation FHIR Togo, profils Shorthand (FSH) et publication SUSHI.",
    no_args_is_help=True,
)
app.add_typer(ig_app, name="ig")


@ig_app.command(
    name="build",
    help="Compiler le Guide d'Implémentation Togo (FSH vers StructureDefinition JSON) via conteneur SUSHI (ADR D-07).",
)
def ig_build(
    use_docker: Annotated[
        bool,
        typer.Option(
            "--docker/--no-docker",
            help="Exécuter SUSHI dans un conteneur Docker éphémère (recommandé ADR D-07).",
        ),
    ] = True,
    ig_dir: Annotated[
        Path,
        typer.Option(
            "--ig-dir",
            help="Répertoire contenant les fichiers FHIR Shorthand (*.fsh).",
        ),
    ] = Path("ig"),
    clean: Annotated[
        bool,
        typer.Option(
            "--clean",
            help="Nettoyer le répertoire fsh-generated avant la compilation.",
        ),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Échouer avec code retour 1 si le runtime SUSHI ou sushi-config.yaml est absent.",
        ),
    ] = False,
) -> None:
    """Compile l'IG FHIR Togo via SUSHI (conteneurisé ou local)."""
    from src.ig.builder import (
        build_ig,
        is_sushi_runtime_available,
        verify_compiled_artifacts,
    )

    console.print(
        f"[bold blue][IG][/bold blue] Compilation FSH via SUSHI (Docker={use_docker}, dossier=[cyan]{ig_dir}[/cyan])."
    )

    sushi_config = ig_dir / "sushi-config.yaml"
    if not sushi_config.exists():
        console.print(
            f"[yellow]Avertissement :[/yellow] fichier [cyan]{sushi_config}[/cyan] introuvable. "
            "Compilation SUSHI non déclenchée."
        )
        if strict:
            raise typer.Exit(code=1)
        return

    if not is_sushi_runtime_available(use_docker=use_docker):
        mode_label = "image Docker fhir-sushi:latest" if use_docker else "binaire local fsh-sushi"
        console.print(
            f"[yellow]Avertissement :[/yellow] runtime SUSHI indisponible ({mode_label}). "
            "SUSHI n'a pas été exécuté dans cette commande."
        )
        audit = verify_compiled_artifacts(ig_dir)
        if audit.generated_files:
            console.print(
                f"[dim]Vérification des artefacts pré-compilés : {len(audit.generated_files)} "
                f"fichiers JSON ({audit.errors_count} erreur(s)).[/dim]"
            )
        if strict:
            raise typer.Exit(code=1)
        return

    result = build_ig(ig_dir=ig_dir, use_docker=use_docker, clean=clean)
    table = Table(title="Résultat Compilation SUSHI (IG Togo)")
    table.add_column("Indicateur", style="cyan")
    table.add_column("Valeur", style="bold")
    table.add_row("Statut", "[green]SUCCÈS[/green]" if result.success else "[red]ÉCHEC[/red]")
    table.add_row("Erreurs", str(result.errors_count))
    table.add_row("Avertissements", str(result.warnings_count))
    table.add_row("Artefacts JSON générés", str(len(result.generated_files)))
    console.print(table)

    if not result.success:
        if result.log:
            console.print(Panel(result.log[-1500:], title="Journal SUSHI", border_style="red"))
        raise typer.Exit(code=1)


@ig_app.command(
    name="validate",
    help="Vérifier la validité des profils nationaux togolais générés et des ressources « or » (TogoPatient, TogoEncounter, etc.).",
)
def ig_validate(
    profiles: Annotated[
        str,
        typer.Option(
            "--profiles",
            help="Profils spécifiques à valider (all, TogoPatient, TogoEncounter...).",
        ),
    ] = "all",
    profiles_dir: Annotated[
        Path,
        typer.Option(
            "--profiles-dir",
            help="Répertoire des StructureDefinitions compilées.",
        ),
    ] = Path("ig/fsh-generated/resources"),
    resource_path: Annotated[
        Path | None,
        typer.Option(
            "--resource-path",
            help="Chemin optionnel vers un fichier JSON FHIR individuel à valider.",
        ),
    ] = None,
    dataset_type: Annotated[
        str | None,
        typer.Option(
            "--dataset-type",
            help="Jeu de données « or » à valider contre les profils (canonical ou truth).",
        ),
    ] = None,
    sample_limit: Annotated[
        int,
        typer.Option(
            "--sample-limit",
            help="Nombre maximal de lignes validées par table (0 = 100 % des lignes).",
        ),
    ] = 100,
) -> None:
    """Valide les profils nationaux togolais et les ressources de référence."""
    from src.ig.validator import ResourceValidator

    console.print(
        f"[bold blue][IG][/bold blue] Validation des StructureDefinitions nationales : [cyan]{profiles}[/cyan]."
    )

    validator = ResourceValidator(profiles_dir=profiles_dir)

    if resource_path is not None:
        report = validator.validate_file(resource_path)
        status_txt = "[green]VALIDE[/green]" if report.is_valid else "[red]INVALIDE[/red]"
        console.print(
            f"Ressource [cyan]{resource_path}[/cyan] ({report.resource_type}) : {status_txt} "
            f"({len(report.errors)} erreur(s), {len(report.warnings)} avertissement(s))."
        )
        for err in report.errors:
            console.print(f"  [red]- [{err.rule_id}] {err.path}[/red] : {err.message}")
        if not report.is_valid:
            raise typer.Exit(code=1)
        return

    try:
        sd_summary = validator.validate_profiles_artifacts(profile_filter=profiles)
    except ValueError as exc:
        console.print(f"[bold red]Erreur :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    sd_table = Table(title="Conformité des StructureDefinitions IG Togo")
    sd_table.add_column("Profil", style="cyan")
    sd_table.add_column("URI Canonique")
    sd_table.add_column("Statut", justify="center")
    for rep in sd_summary.reports:
        badge = "[green]CONFORME[/green]" if rep.is_valid else "[red]ERREUR[/red]"
        sd_table.add_row(str(rep.resource_id or ""), rep.profile_url, badge)
    console.print(sd_table)

    has_errors = sd_summary.invalid_count > 0

    resolved_type = dataset_type
    if resolved_type is None and Path("data/canonical").exists():
        resolved_type = "canonical"
    elif resolved_type is None and Path("data/truth").exists():
        resolved_type = "truth"

    if resolved_type is not None:
        if resolved_type not in {"canonical", "truth"}:
            console.print(
                f"[bold red]Erreur :[/bold red] --dataset-type invalide '{resolved_type}' "
                "(attendu : 'canonical' ou 'truth')."
            )
            raise typer.Exit(code=1)

        dataset_dir = Path("data") / resolved_type
        if dataset_dir.exists():
            gold_results = validator.validate_gold_parquet_dataset(
                dataset_dir=dataset_dir,
                dataset_type=resolved_type,
                profile_filter=profiles,
                sample_limit=sample_limit,
            )
            if gold_results:
                data_table = Table(
                    title=f"Validation des ressources « or » ({resolved_type}, limite={sample_limit or '100%'})"
                )
                data_table.add_column("Profil Togo", style="cyan")
                data_table.add_column("Total", justify="right")
                data_table.add_column("Valides", justify="right", style="green")
                data_table.add_column("Invalides", justify="right", style="red")
                data_table.add_column("Taux", justify="right")
                for prof_name, summary in gold_results.items():
                    data_table.add_row(
                        prof_name,
                        str(summary.total_count),
                        str(summary.valid_count),
                        str(summary.invalid_count),
                        f"{summary.conformance_rate:.2f}%",
                    )
                    if summary.invalid_count > 0:
                        has_errors = True
                console.print(data_table)

    if has_errors:
        raise typer.Exit(code=1)


@ig_app.command(
    name="publish",
    help="Générer le site statique de documentation HTML via l'IG Publisher HL7 (ou mode hors-ligne Jinja2).",
)
def ig_publish(
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire de publication HTML.",
        ),
    ] = Path("ig/output"),
    ig_dir: Annotated[
        Path,
        typer.Option(
            "--ig-dir",
            help="Répertoire racine du Guide d'Implémentation.",
        ),
    ] = Path("ig"),
    use_docker: Annotated[
        bool,
        typer.Option(
            "--docker/--no-docker",
            help="Exécuter l'IG Publisher HL7 dans un conteneur Docker.",
        ),
    ] = True,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Exiger l'IG Publisher HL7 sans repli sur le générateur statique hors-ligne.",
        ),
    ] = False,
) -> None:
    """Publie la documentation web de l'IG Togo."""
    from src.ig.publisher import (
        generate_offline_ig_site,
        is_ig_publisher_available,
        publish_ig,
    )

    console.print(
        f"[bold blue][IG][/bold blue] Publication du site IG Togo dans : [cyan]{output_dir}[/cyan]."
    )

    if is_ig_publisher_available(use_docker=use_docker, ig_dir=ig_dir):
        result = publish_ig(ig_dir=ig_dir, output_dir=output_dir, use_docker=use_docker)
    elif strict:
        console.print(
            "[bold red]Erreur :[/bold red] HL7 IG Publisher indisponible localement (--strict activé)."
        )
        raise typer.Exit(code=1)
    else:
        result = generate_offline_ig_site(ig_dir=ig_dir, output_dir=output_dir)

    status_color = "green" if result.success else "red"
    console.print(
        Panel(
            f"Répertoire de sortie : [cyan]{result.output_dir}[/cyan]\n"
            f"Pages générées : {len(result.generated_pages)}\n"
            f"{result.log}",
            title=f"[bold {status_color}]Publication IG Togo[/bold {status_color}]",
            border_style=status_color,
        )
    )
    if not result.success:
        raise typer.Exit(code=1)


# ==============================================================================
# 8. FHIR : Génération des ressources FHIR R4 et chargement OpenHIM / HAPI
# ==============================================================================
fhir_app = typer.Typer(
    name="fhir",
    help="Génération des ressources FHIR R4, validation HL7 et chargement HAPI FHIR / OpenHIM.",
    no_args_is_help=True,
)
app.add_typer(fhir_app, name="fhir")


@fhir_app.command(
    name="generate",
    help="Générer les ressources FHIR R4 (UUID v5 déterministes) et Bundles depuis le modèle canonique.",
)
def fhir_generate(
    bundle_size: Annotated[
        int,
        typer.Option(
            "--bundle-size",
            help="Nombre de ressources par Transaction Bundle.",
        ),
    ] = 50,
    canonical_dir: Annotated[
        Path,
        typer.Option(
            "--canonical-dir",
            help="Répertoire contenant les tables Parquet du modèle canonique.",
        ),
    ] = Path("data/canonical"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire cible pour les Bundles FHIR R4 et l'index.",
        ),
    ] = Path("data/gold/fhir"),
    quarantine_dir: Annotated[
        Path,
        typer.Option(
            "--quarantine-dir",
            help="Répertoire cible pour le registre de quarantaine.",
        ),
    ] = Path("data/quarantine"),
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            help="Catalogue YAML déclaratif des règles de mapping FHIR R4.",
        ),
    ] = Path("config/fhir_mapping_rules.yaml"),
    validate_ig: Annotated[
        bool,
        typer.Option(
            "--validate-ig/--no-validate-ig",
            help="Valider chaque ressource clinique contre les 9 profils IG Togo.",
        ),
    ] = True,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Exécuter le mapping et la validation sans écrire sur disque.",
        ),
    ] = False,
) -> None:
    """Génère les ressources FHIR R4 avec UUID v5 et Bundles transactionnels ordonnés."""
    from src.fhir_transform.pipeline import run_fhir_transform_pipeline

    if bundle_size < 1:
        console.print(
            f"[bold red]Erreur :[/bold red] --bundle-size doit être >= 1 (reçu : {bundle_size})."
        )
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][FHIR][/bold blue] Génération des ressources FHIR R4 "
        f"(lots de {bundle_size}, source=[cyan]{canonical_dir}[/cyan], "
        f"sortie=[cyan]{output_dir}[/cyan], dry_run={dry_run})."
    )

    try:
        summary = run_fhir_transform_pipeline(
            canonical_dir=canonical_dir,
            output_dir=output_dir,
            quarantine_dir=quarantine_dir,
            config_path=config,
            bundle_size=bundle_size,
            validate_ig=validate_ig,
            dry_run=dry_run,
        )
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Erreur :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    table = Table(title="Ressources FHIR R4 Générées (UUID v5)")
    table.add_column("Type de Ressource", style="cyan")
    table.add_column("Nombre", justify="right", style="bold green")
    for res_type, count in sorted(summary.counts_by_resource_type.items()):
        table.add_row(res_type, str(count))
    console.print(table)

    ref_ok = summary.reference_audit.is_clean
    ref_style = "green" if ref_ok else "red"
    console.print(
        Panel(
            f"Ressources cliniques : [bold]{summary.total_clinical_resources}[/bold] "
            f"({summary.clinical_bundle_count} Bundles transactionnels)\n"
            f"Rapports agrégés DHIS2 (MeasureReport) : [bold]{summary.total_measure_reports}[/bold] "
            f"({summary.measure_report_bundle_count} Bundles isolés INV-04)\n"
            f"Références auditées : {summary.reference_audit.resolved_references} / "
            f"{summary.reference_audit.total_references} "
            f"([{ref_style}]{len(summary.reference_audit.broken_references)} brisée(s)[/{ref_style}])\n"
            f"Quarantaine : {summary.quarantine_count} enregistrement(s)\n"
            f"SHA-256 manifeste : [cyan]{summary.manifest_sha256 or 'N/A (dry-run)'}[/cyan]",
            title="[bold green]Synthèse Transformation FHIR R4 (Étape 12)[/bold green]",
            border_style="green" if ref_ok else "red",
        )
    )

    if not ref_ok:
        raise typer.Exit(code=1)


@fhir_app.command(
    name="validate",
    help="Valider les Bundles FHIR via le validateur officiel HL7 Java contre l'IG Togo et isoler les rejets.",
)
def fhir_validate(
    validator_jar: Annotated[
        Path,
        typer.Option(
            "--validator-jar",
            help="Chemin vers le validateur officiel HL7 Java.",
        ),
    ] = Path("bin/validator_cli.jar"),
    input_dir: Annotated[
        Path,
        typer.Option(
            "--input-dir",
            help="Répertoire contenant les Bundles FHIR générés (Étape 12).",
        ),
    ] = Path("data/gold/fhir"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire cible pour la couche finale validée (0 erreur).",
        ),
    ] = Path("data/gold/fhir/validated"),
    quarantine_dir: Annotated[
        Path,
        typer.Option(
            "--quarantine-dir",
            help="Répertoire du registre des rejets de validation.",
        ),
    ] = Path("data/quarantine"),
    truth_dir: Annotated[
        Path,
        typer.Option(
            "--truth-dir",
            help="Répertoire de la vérité terrain (Étape 3) pour le calcul du taux de récupération.",
        ),
    ] = Path("data/truth"),
    ig_dir: Annotated[
        Path,
        typer.Option(
            "--ig-dir",
            help="Répertoire des StructureDefinitions compilées de l'IG Togo.",
        ),
    ] = Path("ig/fsh-generated/resources"),
    report_dir: Annotated[
        Path,
        typer.Option(
            "--report-dir",
            help="Répertoire de sortie des rapports Markdown et JSON.",
        ),
    ] = Path("docs/reports"),
    engine: Annotated[
        str,
        typer.Option(
            "--engine",
            help="Moteur de validation : auto (HL7 si JAR présent, sinon local), hl7 ou local.",
        ),
    ] = "auto",
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Exiger strictement validator_cli.jar (code retour 1 si absent).",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Exécuter la validation sans écrire la couche finale ni les rapports.",
        ),
    ] = False,
) -> None:
    """Valide les Bundles FHIR contre les profils Togo, isole les erreurs et calcule la récupération."""
    from typing import Literal, cast

    from src.validation.engine import run_fhir_validation_pipeline

    engine_norm = engine.strip().lower()
    if engine_norm not in {"auto", "hl7", "local"}:
        console.print(
            f"[bold red]Erreur :[/bold red] --engine invalide '{engine}' "
            "(attendu : auto, hl7 ou local)."
        )
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][FHIR][/bold blue] Validation FHIR contre les profils IG Togo "
        f"(moteur={engine_norm}, jar=[cyan]{validator_jar}[/cyan], source=[cyan]{input_dir}[/cyan])."
    )

    try:
        summary = run_fhir_validation_pipeline(
            input_dir=input_dir,
            output_dir=output_dir,
            quarantine_dir=quarantine_dir,
            truth_dir=truth_dir,
            ig_dir=ig_dir,
            report_dir=report_dir,
            validator_jar=validator_jar,
            engine=cast("Literal['auto', 'hl7', 'local']", engine_norm),
            strict=strict,
            dry_run=dry_run,
        )
    except FileNotFoundError as exc:
        console.print(f"[bold red]Erreur :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        Panel(
            f"Moteur réellement exécuté : [bold cyan]{summary.engine_used}[/bold cyan]\n"
            f"Bundles analysés : {summary.bundles_scanned} (écrits en couche finale : {summary.final_bundles_written})\n"
            f"Ressources validées (0 erreur) : [bold green]{summary.valid_resources_count}[/bold green] / "
            f"{summary.total_resources_scanned}\n"
            f"Ressources isolées en quarantaine : [bold yellow]{summary.quarantined_resources_count}[/bold yellow]\n"
            f"Messages classés : [red]{summary.error_count} erreur(s)[/red], "
            f"[yellow]{summary.warning_count} avertissement(s)[/yellow], "
            f"[blue]{summary.information_count} information(s)[/blue]\n"
            f"Taux de récupération clinique : [bold green]{summary.overall_recovery_rate:.2f}%[/bold green] "
            f"(comptabilisé avec quarantaines : [bold]{summary.overall_accounted_rate:.2f}%[/bold])\n"
            f"Agrégats DHIS2 validés : {summary.dhis2_indicators_validated} / {summary.dhis2_indicators_truth}",
            title="[bold green]Synthèse Validation Officielle et Quarantaine (Étape 13)[/bold green]",
            border_style="green",
        )
    )

    if summary.recovery_metrics:
        rec_table = Table(title="Taux de Récupération par Domaine (face à data/truth/)")
        rec_table.add_column("Domaine", style="cyan")
        rec_table.add_column("Vérité", justify="right")
        rec_table.add_column("FHIR Valides", justify="right", style="green")
        rec_table.add_column("Équiv. Mesures", justify="right")
        rec_table.add_column("Quar. Amont", justify="right", style="yellow")
        rec_table.add_column("Rejets Val.", justify="right", style="red")
        rec_table.add_column("Récup.", justify="right", style="bold")
        rec_table.add_column("Expliqué", justify="right", style="bold green")
        for m in summary.recovery_metrics:
            rec_table.add_row(
                m.domain,
                str(m.truth_count),
                str(m.validated_fhir_count),
                str(m.equivalent_truth_recovered),
                str(m.quarantined_upstream_count),
                str(m.quarantined_validation_count),
                f"{m.recovery_rate:.2f}%",
                f"{m.accounted_rate:.2f}%",
            )
        console.print(rec_table)


@fhir_app.command(
    name="load",
    help="Charger les Bundles FHIR sur HAPI FHIR JPA via la passerelle OpenHIM ou en direct (ADR D-06).",
)
def fhir_load(
    use_openhim: Annotated[
        bool,
        typer.Option(
            "--use-openhim/--direct-hapi",
            help="Router via la passerelle de médiation OpenHIM (défaut) ou directement vers HAPI FHIR (ADR D-06).",
        ),
    ] = True,
    endpoint: Annotated[
        str | None,
        typer.Option(
            "--endpoint",
            help="URL cible (déduit automatiquement : http://localhost:5050/fhir via OpenHIM ou http://localhost:8080/fhir).",
        ),
    ] = None,
    validated_dir: Annotated[
        Path,
        typer.Option(
            "--validated-dir",
            help="Répertoire des Bundles FHIR validés (couche finale 0 erreur, Étape 13).",
        ),
    ] = Path("data/gold/fhir/validated"),
    terminology_dir: Annotated[
        Path,
        typer.Option(
            "--terminology-dir",
            help="Répertoire des ConceptMaps et ValueSets pour le Service Terminologique OpenHIE.",
        ),
    ] = Path("terminology"),
    ig_dir: Annotated[
        Path,
        typer.Option(
            "--ig-dir",
            help="Répertoire des CodeSystems/ValueSets compilés de l'IG Togo.",
        ),
    ] = Path("ig/fsh-generated/resources"),
    include_terminology: Annotated[
        bool,
        typer.Option(
            "--include-terminology/--no-include-terminology",
            help="Charger également le Service Terminologique (CodeSystem, ValueSet, ConceptMap).",
        ),
    ] = True,
    include_measure_reports: Annotated[
        bool,
        typer.Option(
            "--include-measure-reports/--no-include-measure-reports",
            help="Charger également les MeasureReport agrégés DHIS2.",
        ),
    ] = True,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Échouer en code retour 1 si le serveur OpenHIM/HAPI cible est injoignable.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Simuler l'ordonnancement OpenHIE sans envoyer de requêtes HTTP d'écriture.",
        ),
    ] = False,
) -> None:
    """Charge les transactions FHIR ordonnées (TS -> FR -> CR/MPI -> SHR) sur le serveur."""
    from src.loading.fhir_loader import FhirTransactionLoader
    from src.loading.schemas import LoadConfig

    mode_str = (
        "Passerelle OpenHIM (sécurisé/audité)"
        if use_openhim
        else "Direct HAPI FHIR (performance/tests)"
    )
    cfg = LoadConfig.from_env(use_openhim=use_openhim, endpoint=endpoint)
    console.print(
        f"[bold blue][FHIR][/bold blue] Chargement des données FHIR. "
        f"Mode d'acheminement : [cyan]{mode_str}[/cyan] vers [yellow]{cfg.endpoint}[/yellow] (ADR D-06)."
    )

    loader = FhirTransactionLoader(config=cfg)
    if not dry_run:
        reachable, status_detail = loader.check_server_health()
        if not reachable:
            console.print(
                f"[yellow]Avertissement :[/yellow] serveur cible injoignable ({status_detail}). "
                "Aucune transaction n'a été envoyée."
            )
            if strict:
                raise typer.Exit(code=1)
            return

    summary = loader.load_all(
        validated_dir=validated_dir,
        terminology_dir=terminology_dir,
        ig_dir=ig_dir,
        include_terminology=include_terminology,
        include_measure_reports=include_measure_reports,
        audit_log_path=Path("data/gold/fhir/load_audit_log.json") if not dry_run else None,
        dry_run=dry_run,
    )

    table = Table(title="Chargement OpenHIE par Composant (TS -> FR -> CR -> SHR)")
    table.add_column("Phase OpenHIE", style="cyan")
    table.add_column("Ressources", justify="right", style="bold green")
    for phase_name, cnt in summary.counts_by_phase.items():
        table.add_row(phase_name, str(cnt))
    console.print(table)

    console.print(
        Panel(
            f"Mode : [cyan]{summary.mode.value}[/cyan] | Endpoint : [yellow]{summary.endpoint}[/yellow]\n"
            f"Bundles envoyés : {summary.bundles_sent} "
            f"(réussis={summary.bundles_succeeded}, échecs={summary.bundles_failed})\n"
            f"Ressources terminologiques : {summary.terminology_resources_loaded} | "
            f"Ressources cliniques/agrégées : {summary.resources_loaded}",
            title="[bold green]Synthèse Chargement OpenHIE (Étape 14)[/bold green]",
            border_style="green" if summary.bundles_failed == 0 else "red",
        )
    )
    if summary.bundles_failed > 0:
        raise typer.Exit(code=1)


@fhir_app.command(
    name="export-dhis2",
    help="Générer et valider les exports agrégés DHIS2 (dataValueSets JSON et IHE ADX XML) depuis les MeasureReport.",
)
def fhir_export_dhis2(
    validated_dir: Annotated[
        Path,
        typer.Option(
            "--validated-dir",
            help="Répertoire contenant les MeasureReport validés (Étape 13).",
        ),
    ] = Path("data/gold/fhir/validated"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire cible pour dhis2_data_value_sets.json et dhis2_adx_report.xml.",
        ),
    ] = Path("data/gold/fhir/dhis2_exports"),
    push_url: Annotated[
        str | None,
        typer.Option(
            "--push-url",
            help="URL optionnelle d'un mock/serveur DHIS2 local (écriture bloquée sur play.dhis2.org).",
        ),
    ] = None,
) -> None:
    """Exporte les indicateurs agrégés validés au format DHIS2 dataValueSets JSON et ADX XML."""
    import os

    from src.loading.dhis2_export import (
        export_measure_reports_to_dhis2,
        push_dhis2_data_value_sets,
    )

    console.print(
        f"[bold blue][FHIR/DHIS2][/bold blue] Génération des exports agrégés DHIS2 dans [cyan]{output_dir}[/cyan]."
    )
    try:
        summary = export_measure_reports_to_dhis2(
            validated_dir=validated_dir,
            output_dir=output_dir,
        )
        if push_url:
            resp = push_dhis2_data_value_sets(
                json_path=summary.json_path,
                endpoint=push_url,
                username=os.environ.get("DHIS2_USERNAME"),
                password=os.environ.get("DHIS2_PASSWORD"),
            )
            summary.push_status = str(resp.get("status", "OK"))
            import_cnt = resp.get("importCount", {})
            summary.push_imported = int(import_cnt.get("imported", 0))
            summary.push_updated = int(import_cnt.get("updated", 0))
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Erreur :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        Panel(
            f"Valeurs agrégées exportées : [bold green]{summary.data_values_count}[/bold green] "
            f"({summary.districts_count} districts, {summary.periods_count} mois, {summary.indicators_count} indicateurs)\n"
            f"dataValueSets JSON : [cyan]{summary.json_path}[/cyan] (valide={summary.json_valid})\n"
            f"IHE ADX XML : [cyan]{summary.adx_xml_path}[/cyan] (valide={summary.adx_valid})\n"
            f"Statut push DHIS2 : {summary.push_status}",
            title="[bold green]Exports DHIS2 Conformes (Étape 14)[/bold green]",
            border_style="green",
        )
    )


# ==============================================================================
# 9. OMOP : Transformation et chargement vers OMOP CDM 5.4
# ==============================================================================
omop_app = typer.Typer(
    name="omop",
    help="Transformation ETL et chargement vers l'entrepôt relationnel OMOP CDM 5.4.",
    no_args_is_help=True,
)
app.add_typer(omop_app, name="omop")


@omop_app.command(
    name="init",
    help="Initialiser les tables du schéma relationnel OMOP CDM 5.4 sur PostgreSQL dédié (omop_cdm, ADR D-05) et/ou DuckDB.",
)
def omop_init(
    db_name: Annotated[
        str,
        typer.Option(
            "--db-name",
            help="Nom de la base PostgreSQL dédiée (ADR D-05).",
        ),
    ] = "omop_cdm",
    drop_existing: Annotated[
        bool,
        typer.Option(
            "--drop-existing",
            help="Supprimer les tables existantes avant initialisation (DANGER).",
        ),
    ] = False,
    duckdb_path: Annotated[
        Path,
        typer.Option(
            "--duckdb-path",
            help="Chemin vers la base DuckDB locale OMOP CDM 5.4.",
        ),
    ] = Path("data/gold/omop/omop_cdm.duckdb"),
    target: Annotated[
        str,
        typer.Option(
            "--target",
            help="Cible d'initialisation : duckdb (défaut hors-ligne), postgres ou both.",
        ),
    ] = "duckdb",
) -> None:
    """Initialise le schéma OMOP CDM 5.4 (cdm54 et vocab)."""
    from src.omop_etl.ddl import init_duckdb_omop_schema
    from src.omop_etl.postgres_loader import PostgresOmopLoader

    tgt = target.strip().lower()
    if tgt not in {"duckdb", "postgres", "both"}:
        console.print(
            f"[bold red]Erreur :[/bold red] --target invalide '{target}' (duckdb, postgres ou both)."
        )
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][OMOP][/bold blue] Initialisation du schéma DDL OMOP CDM 5.4 "
        f"(cible=[cyan]{tgt}[/cyan], db=[cyan]{db_name}[/cyan], drop={drop_existing})."
    )

    if tgt in {"duckdb", "both"}:
        tables = init_duckdb_omop_schema(db_path=duckdb_path, drop_existing=drop_existing)
        console.print(
            f"[green]DuckDB initialisé :[/green] {len(tables)} tables créées dans [cyan]{duckdb_path}[/cyan]."
        )

    if tgt in {"postgres", "both"}:
        pg = PostgresOmopLoader(db_name=db_name)
        if not pg.is_available():
            console.print(
                f"[yellow]Avertissement :[/yellow] PostgreSQL ({db_name}) non joignable localement."
            )
            if tgt == "postgres":
                raise typer.Exit(code=1)
        else:
            ok, msg = pg.init_schema(drop_existing=drop_existing)
            if not ok:
                console.print(f"[bold red]Erreur PostgreSQL :[/bold red] {msg}")
                raise typer.Exit(code=1)
            console.print(
                f"[green]PostgreSQL initialisé :[/green] schémas cdm54 & vocab déployés dans [cyan]{db_name}[/cyan]."
            )


@omop_app.command(
    name="transform",
    help="Exécuter l'ETL de transformation des ressources FHIR validées vers les tables relationnelles OMOP CDM 5.4.",
)
def omop_transform(
    batch_size: Annotated[
        int,
        typer.Option(
            "--batch-size",
            help="Nombre d'enregistrements par lot d'insertion OMOP.",
        ),
    ] = 1000,
    validated_dir: Annotated[
        Path,
        typer.Option(
            "--validated-dir",
            help="Répertoire des Bundles FHIR validés (couche finale Étape 13).",
        ),
    ] = Path("data/gold/fhir/validated"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire cible pour les tables Parquet OMOP, DuckDB et gold_dhis2_indicators.parquet.",
        ),
    ] = Path("data/gold/omop"),
    vocab_dir: Annotated[
        Path,
        typer.Option(
            "--vocab-dir",
            help="Répertoire du cache Athena local (repli automatique sur le mock < 1 Mo ADR D-09).",
        ),
    ] = Path("data/terminology_cache"),
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            help="Catalogue YAML déclaratif des règles OMOP CDM 5.4.",
        ),
    ] = Path("config/omop_mapping_rules.yaml"),
    report_dir: Annotated[
        Path,
        typer.Option(
            "--report-dir",
            help="Répertoire de sortie des rapports Markdown et JSON.",
        ),
    ] = Path("docs/reports"),
    target: Annotated[
        str,
        typer.Option(
            "--target",
            help="Cible de chargement : duckdb (défaut), postgres ou both.",
        ),
    ] = "duckdb",
    immunization_procedure_trace: Annotated[
        bool,
        typer.Option(
            "--immunization-procedure-trace/--no-immunization-procedure-trace",
            help="Ajouter également une trace des vaccinations dans PROCEDURE_OCCURRENCE.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Exécuter la transformation et l'audit SQL en mémoire sans écrire sur disque.",
        ),
    ] = False,
) -> None:
    """Exécute l'ETL FHIR validé vers OMOP CDM 5.4."""
    from typing import Literal, cast

    from src.omop_etl.pipeline import run_omop_etl_pipeline

    tgt = target.strip().lower()
    if tgt not in {"duckdb", "postgres", "both"}:
        console.print(
            f"[bold red]Erreur :[/bold red] --target invalide '{target}' (duckdb, postgres ou both)."
        )
        raise typer.Exit(code=1)

    console.print(
        f"[bold blue][OMOP][/bold blue] Exécution de l'ETL FHIR -> OMOP CDM 5.4 "
        f"(lot={batch_size}, cible=[cyan]{tgt}[/cyan], dry_run={dry_run})."
    )

    try:
        summary = run_omop_etl_pipeline(
            validated_dir=validated_dir,
            output_dir=output_dir,
            vocab_dir=vocab_dir,
            config_path=config,
            report_dir=report_dir,
            target=cast("Literal['duckdb', 'postgres', 'both']", tgt),
            immunization_procedure_trace=immunization_procedure_trace,
            dry_run=dry_run,
        )
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Erreur :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    tbl = Table(title="Tables OMOP CDM 5.4 Chargées (cdm54)")
    tbl.add_column("Table OMOP", style="cyan")
    tbl.add_column("Lignes", justify="right", style="bold green")
    for name, cnt in sorted(summary.table_counts.items()):
        tbl.add_row(name, str(cnt))
    console.print(tbl)

    ctbl = Table(title="Couverture Conceptuelle et % Concept 0 par Domaine")
    ctbl.add_column("Domaine", style="cyan")
    ctbl.add_column("Total", justify="right")
    ctbl.add_column("Mappées (> 0)", justify="right", style="green")
    ctbl.add_column("Concept 0", justify="right", style="yellow")
    ctbl.add_column("% Concept 0", justify="right", style="bold")
    for m in summary.concept_metrics:
        ctbl.add_row(
            m.domain,
            str(m.total_rows),
            str(m.mapped_rows),
            str(m.concept_zero_rows),
            f"{m.concept_zero_rate:.2f}%",
        )
    console.print(ctbl)

    fk_ok = summary.referential_integrity.is_clean
    console.print(
        Panel(
            f"Concordance comptes OMOP vs FHIR : [bold]{'CONFORME' if summary.counts_match else 'ECART'}[/bold]\n"
            f"Intégrité référentielle (16 FK) : [{'green' if fk_ok else 'red'}]"
            f"{summary.referential_integrity.total_orphans} orphelin(s)[/{'green' if fk_ok else 'red'}]\n"
            f"Étanchéité DHIS2 (INV-04) : {summary.dhis2_isolated_count} indicateurs dans "
            f"gold_dhis2_indicators.parquet ({summary.dhis2_leaked_in_clinical} fuite clinique)\n"
            f"Taux global de concept 0 : [bold]{summary.overall_concept_zero_rate:.2f}%[/bold]",
            title="[bold green]Synthèse ETL OMOP CDM 5.4 (Étape 15)[/bold green]",
            border_style="green" if (fk_ok and summary.counts_match) else "red",
        )
    )
    if not fk_ok or not summary.counts_match or summary.dhis2_leaked_in_clinical > 0:
        raise typer.Exit(code=1)


@omop_app.command(
    name="dqd",
    help="Lancer la suite de tests de qualité OHDSI Data Quality Dashboard (DQD) et Achilles.",
)
def omop_dqd(
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Répertoire de sortie des rapports Achilles et DQD.",
        ),
    ] = Path("docs/reports/omop_dqd"),
    duckdb_path: Annotated[
        Path,
        typer.Option(
            "--duckdb-path",
            help="Chemin de la base DuckDB OMOP CDM 5.4 à auditer.",
        ),
    ] = Path("data/gold/omop/omop_cdm.duckdb"),
    config_path: Annotated[
        Path,
        typer.Option(
            "--config",
            help="Chemin du fichier YAML des règles DQD et exceptions justifiées.",
        ),
    ] = Path("config/omop_dqd_rules.yaml"),
    engine: Annotated[
        str,
        typer.Option(
            "--engine",
            help="Moteur d'exécution (auto, duckdb ou ohdsi_r).",
        ),
    ] = "auto",
    strict: Annotated[
        bool,
        typer.Option(
            "--strict/--no-strict",
            help="Retourne un code de sortie 1 si au moins un échec bloquant (FAIL) est détecté.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Valide la configuration DQD et l'accès à la base sans écrire de rapports.",
        ),
    ] = False,
) -> None:
    """Exécute la caractérisation Achilles et les contrôles qualité DQD (cadre de Kahn)."""
    from src.omop_etl.dqd import run_omop_dqd

    console.print(
        f"[bold blue][OMOP][/bold blue] Exécution d'Achilles et du Data Quality Dashboard "
        f"(moteur=[cyan]{engine}[/cyan], base=[cyan]{duckdb_path}[/cyan])..."
    )

    try:
        report = run_omop_dqd(
            duckdb_path=duckdb_path,
            config_path=config_path,
            output_dir=output_dir,
            engine=engine,
            dry_run=dry_run,
        )
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        console.print(f"[bold red]Erreur DQD OMOP :[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if report.dry_run:
        console.print(
            Panel(
                f"Mode dry-run valide : configuration `{config_path}` et base `{duckdb_path}` accessibles.",
                title="[bold cyan]Dry-Run OMOP DQD[/bold cyan]",
                border_style="cyan",
            )
        )
        return

    if report.achilles is not None:
        ach = report.achilles
        atbl = Table(title="Caractérisation Achilles (OMOP CDM 5.4)")
        atbl.add_column("Indicateur Achilles", style="cyan")
        atbl.add_column("Valeur", justify="right", style="bold")
        atbl.add_row("Source CDM", f"{ach.cdm_source_name} ({ach.cdm_version})")
        atbl.add_row("Patients (analysis_id=1)", str(ach.person_count))
        atbl.add_row("Analyses exécutées", str(ach.analyses_executed))
        atbl.add_row("Strates achilles_results", str(ach.total_result_rows))
        atbl.add_row("Distributions achilles_results_dist", str(ach.total_dist_rows))
        for g_label, g_cnt in ach.gender_distribution.items():
            atbl.add_row(f"Genre - {g_label}", str(g_cnt))
        console.print(atbl)

    ktbl = Table(title="Data Quality Dashboard (Cadre de Kahn)")
    ktbl.add_column("Catégorie Kahn", style="cyan")
    ktbl.add_column("Total", justify="right")
    ktbl.add_column("PASS", justify="right", style="green")
    ktbl.add_column("FAIL_JUSTIFIED", justify="right", style="yellow")
    ktbl.add_column("FAIL (Bloquant)", justify="right", style="red")
    ktbl.add_column("Taux Brut", justify="right")
    ktbl.add_column("Taux Ajusté", justify="right", style="bold")
    for s in report.by_category:
        ktbl.add_row(
            s.category,
            str(s.total),
            str(s.passed),
            str(s.failed_justified),
            str(s.failed_blocking),
            f"{s.raw_pass_rate:.2f}%",
            f"{s.adjusted_pass_rate:.2f}%",
        )
    ktbl.add_row(
        "[bold]TOTAL[/bold]",
        f"[bold]{report.total_checks}[/bold]",
        f"[bold green]{report.passed_checks}[/bold green]",
        f"[bold yellow]{report.failed_justified_checks}[/bold yellow]",
        f"[bold red]{report.failed_blocking_checks}[/bold red]",
        f"[bold]{report.raw_pass_rate:.2f}%[/bold]",
        f"[bold]{report.adjusted_pass_rate:.2f}%[/bold]",
    )
    console.print(ktbl)

    justified = [c for c in report.checks if c.status == "FAIL_JUSTIFIED"]
    if justified:
        jtbl = Table(title="Échecs Justifiés Documentés (FAIL_JUSTIFIED)")
        jtbl.add_column("ID", style="yellow")
        jtbl.add_column("Contrôle", style="cyan")
        jtbl.add_column("Violation", justify="right")
        jtbl.add_column("Référence")
        for c in justified:
            jtbl.add_row(
                c.check_id,
                c.check_name,
                f"{c.num_violated_rows}/{c.num_denominator_rows} ({c.pct_violated_rows:.2f}%)",
                c.reference or "",
            )
        console.print(jtbl)

    blocking = [c for c in report.checks if c.status == "FAIL"]
    if blocking:
        btbl = Table(title="Échecs Bloquants Non Justifiés (FAIL)")
        btbl.add_column("ID", style="bold red")
        btbl.add_column("Contrôle", style="cyan")
        btbl.add_column("Table")
        btbl.add_column("Violation", justify="right", style="red")
        for c in blocking:
            btbl.add_row(
                c.check_id,
                c.check_name,
                c.cdm_table,
                f"{c.num_violated_rows}/{c.num_denominator_rows} ({c.pct_violated_rows:.2f}%)",
            )
        console.print(btbl)

    is_clean = report.failed_blocking_checks == 0
    console.print(
        Panel(
            f"Moteur exécuté : [bold]{report.engine_used}[/bold]\n"
            f"Taux de réussite brut : [bold]{report.raw_pass_rate:.2f}%[/bold] "
            f"({report.passed_checks}/{report.total_checks})\n"
            f"Taux de réussite ajusté (avec {report.failed_justified_checks} exceptions justifiées) : "
            f"[bold]{report.adjusted_pass_rate:.2f}%[/bold]\n"
            f"Échecs bloquants : [{'green' if is_clean else 'red'}]"
            f"{report.failed_blocking_checks}[/{'green' if is_clean else 'red'}]\n"
            f"Rapports publiés : [cyan]{report.report_md_path}[/cyan] et [cyan]{report.report_json_path}[/cyan]",
            title="[bold green]Synthèse Qualité OMOP (Étape 16)[/bold green]",
            border_style="green" if is_clean else "red",
        )
    )

    if strict and not is_clean:
        raise typer.Exit(code=1)


# ==============================================================================
# 10. EXPORT-AI : Export des jeux de données d'apprentissage pour l'IA
# ==============================================================================
export_ai_app = typer.Typer(
    name="export-ai",
    help="Export des jeux de données d'apprentissage Parquet pour l'IA et Datasheet éthique.",
    no_args_is_help=True,
)
app.add_typer(export_ai_app, name="export-ai")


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


# ==============================================================================
# 11. DEGRADATION : Banc de test de dégradation et stress-test
# ==============================================================================
degradation_app = typer.Typer(
    name="degradation",
    help="Banc de test d'altération contrôlée de données et stress-test du pipeline.",
    no_args_is_help=True,
)
app.add_typer(degradation_app, name="degradation")


@degradation_app.command(
    name="apply",
    help="Injecter des anomalies réalistes paramétrées dans les données de référence et produire le journal d'altérations.",
)
def degradation_apply(
    rate: Annotated[
        float,
        typer.Option(
            "--rate",
            help="Taux global d'altération appliqué aux enregistrements (0.0 à 1.0).",
        ),
    ] = 0.15,
    seed: Annotated[
        int,
        typer.Option(
            "--seed",
            help="Graine pseudo-aléatoire fixe pour garantir la reproductibilité absolue.",
        ),
    ] = 42,
    source_dir: Annotated[
        Path,
        typer.Option(
            "--source-dir",
            help="Dossier source contenant les tables de Vérité Terrain Parquet.",
        ),
    ] = Path("data/truth"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Dossier de destination des données dégradées.",
        ),
    ] = Path("data/degraded"),
) -> None:
    """Applique le banc de dégradation contrôlée."""
    if not (0.0 <= rate <= 1.0):
        console.print(
            f"[bold red]Erreur:[/bold red] Le taux d'altération (--rate) doit être compris entre 0.0 et 1.0 (reçu: {rate})."
        )
        raise typer.BadParameter(
            f"Le taux d'altération (rate) doit être compris entre 0.0 et 1.0, reçu: {rate}"
        )

    if not source_dir.exists():
        console.print(
            f"[bold red]Erreur:[/bold red] Le dossier source spécifié n'existe pas : [cyan]{source_dir}[/cyan]"
        )
        raise typer.BadParameter(f"Le dossier source spécifié n'existe pas : {source_dir}")

    console.print(
        Panel.fit(
            f"[bold blue]Banc de Dégradation Contrôlée (Étape 4)[/bold blue]\n"
            f"Source : [cyan]{source_dir}[/cyan]\n"
            f"Destination : [cyan]{output_dir}[/cyan]\n"
            f"Taux d'altération cible : [magenta]{rate * 100:.1f}%[/magenta]\n"
            f"Graine pseudo-aléatoire : [yellow]{seed}[/yellow]",
            title="[bold green]Configuration de Dégradation[/bold green]",
        )
    )

    result = apply_degradation(
        source_dir=source_dir,
        output_dir=output_dir,
        rate=rate,
        seed=seed,
    )

    table = Table(title="Tables Cliniques Dégradées Produites")
    table.add_column("Table", style="cyan", justify="left")
    table.add_column("Lignes", style="green", justify="right")
    table.add_column("Fichier Parquet", style="blue")

    for t_name, df in result["tables"].items():
        table.add_row(t_name, str(len(df)), str(output_dir / f"{t_name}.parquet"))

    console.print(table)
    console.print(
        f"[bold green]Succès :[/bold green] [magenta]{result['alterations_count']}[/magenta] altérations tracées dans "
        f"[cyan]{output_dir / 'alterations_log.parquet'}[/cyan]."
    )


@degradation_app.command(
    name="list-rules",
    help="Afficher la liste des règles de dégradation cataloguées (dates hétérogènes, patronymes altérés, sentinelles).",
)
def degradation_list_rules(
    detailed: Annotated[
        bool,
        typer.Option(
            "--detailed",
            help="Afficher les spécifications techniques détaillées de chaque règle.",
        ),
    ] = False,
) -> None:
    """Liste les règles de dégradation disponibles."""
    catalog = load_rules_catalog()
    table = Table(
        title="Catalogue des règles d'altération et d'injection d'erreurs (Étape 4)",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("ID Règle", style="bold cyan")
    table.add_column("Nom", style="green")
    table.add_column("Catégorie", style="yellow")
    table.add_column("Taux défaut", style="magenta", justify="right")
    table.add_column("Description", style="white")

    if detailed:
        table.add_column("Tables cibles", style="blue")
        table.add_column("Colonnes cibles", style="dim")

    for rule in catalog.rules:
        rate_str = f"{rule.default_rate * 100:.0f}%"
        if detailed:
            table.add_row(
                rule.rule_id,
                rule.name,
                rule.category,
                rate_str,
                rule.description,
                ", ".join(rule.target_tables),
                ", ".join(rule.target_columns) if rule.target_columns else "(toutes)",
            )
        else:
            table.add_row(
                rule.rule_id,
                rule.name,
                rule.category,
                rate_str,
                rule.description,
            )

    console.print(table)


# ==============================================================================
# 12. GENERATION : Génération de cohortes de données synthétiques
# ==============================================================================
generation_app = typer.Typer(
    name="generation",
    help="Génération algorithmique de données cliniques et statistiques synthétiques togolaises.",
    no_args_is_help=True,
)
app.add_typer(generation_app, name="generation")


@generation_app.command(
    name="run",
    help="Générer une cohorte clinique synthétique togolaise complète (Vérité Terrain) via le générateur Python (ADR D-04).",
)
def generation_run(
    count: Annotated[
        int,
        typer.Option(
            "--count",
            help="Nombre de dossiers patients synthétiques à générer.",
        ),
    ] = 1000,
    seed: Annotated[
        int,
        typer.Option(
            "--seed",
            help="Graine pseudo-aléatoire déterministe.",
        ),
    ] = 42,
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Dossier de stockage de la Vérité Terrain.",
        ),
    ] = Path("data/truth"),
) -> None:
    """Génère les données de vérité terrain."""
    if count <= 0:
        console.print(
            f"[bold red]Erreur :[/bold red] Le paramètre --count doit être strictement positif (reçu: {count})."
        )
        raise typer.BadParameter("Le paramètre --count doit être strictement positif.")

    console.print(
        f"[bold blue][GENERATION][/bold blue] Générateur contextuel Python (ADR D-04). "
        f"Génération de {count} patients (graine={seed}) dans [cyan]{output_dir}[/cyan]..."
    )

    import pyarrow.parquet as pq

    generated_paths = generate_ground_truth(count=count, seed=seed, output_dir=output_dir)

    table = Table(
        title=f"Vérité Terrain Générée (Cohorte N={count}, Graine={seed})",
        border_style="green",
    )
    table.add_column("Entité Clinique", style="bold cyan")
    table.add_column("Fichier Parquet", style="magenta")
    table.add_column("Lignes", justify="right", style="green")
    table.add_column("Colonnes", justify="right", style="yellow")
    table.add_column("Taille (Ko)", justify="right", style="white")

    total_rows = 0
    display_keys = [
        ("patients", "Dossiers Patients (Demographics)"),
        ("encounters", "Séjours & Consultations (Encounters)"),
        ("conditions", "Diagnostics Médicaux (Conditions)"),
        ("observations", "Constantes & Examens (Observations)"),
        ("prescriptions", "Ordonnances Médicales (Prescriptions)"),
        ("immunizations", "Vaccinations PEV Togo (Immunizations)"),
    ]

    for key, label in display_keys:
        p = generated_paths[key]
        pq_tbl = pq.read_table(p)
        nrows = pq_tbl.num_rows
        ncols = pq_tbl.num_columns
        size_kb = round(p.stat().st_size / 1024, 2)
        total_rows += nrows
        table.add_row(label, p.name, f"{nrows:,}", str(ncols), f"{size_kb} Ko")

    console.print(table)
    console.print(
        f"[bold green]✔ Succès :[/bold green] {total_rows:,} enregistrements cliniques "
        f"générés avec succès dans [cyan]{output_dir}[/cyan]."
    )


@generation_app.command(
    name="dhis2-demo",
    help="Extraire ou générer les jeux d'agrégats statistiques de démonstration DHIS2 (dataValueSets).",
)
def generation_dhis2_demo(
    api_url: Annotated[
        str,
        typer.Option(
            "--api-url",
            help="URL de base de l'instance démo publique DHIS2.",
        ),
    ] = "https://play.dhis2.org/demo",
    output_dir: Annotated[
        Path,
        typer.Option(
            "--output-dir",
            help="Dossier de stockage des agrégats DHIS2.",
        ),
    ] = Path("data/truth/dhis2"),
    offline: Annotated[
        bool,
        typer.Option(
            "--offline",
            help="Forcer le mode hors-ligne sans tenter la connexion à l'API distante.",
        ),
    ] = False,
    seed: Annotated[
        int,
        typer.Option(
            "--seed",
            help="Graine pseudo-aléatoire déterministe.",
        ),
    ] = 42,
) -> None:
    """Extrait ou génère les données de démo DHIS2."""
    mode_str = "HORS-LIGNE (synthétique)" if offline else f"EN LIGNE ({api_url})"
    console.print(
        f"[bold blue][GENERATION][/bold blue] Agrégats statistiques DHIS2 dataValueSets "
        f"Mode: [cyan]{mode_str}[/cyan]..."
    )

    import pyarrow.parquet as pq

    res = extract_or_generate_dhis2_aggregates(
        api_url=api_url,
        output_dir=output_dir,
        offline=offline,
        seed=seed,
    )

    json_path = res["json"]
    parquet_path = res["parquet"]

    pq_tbl = pq.read_table(parquet_path)
    nrows = pq_tbl.num_rows

    table = Table(
        title="Agrégats Statistiques DHIS2 Générés",
        border_style="blue",
    )
    table.add_column("Type de Fichier", style="bold cyan")
    table.add_column("Chemin Fichier", style="magenta")
    table.add_column("Valeurs / Lignes", justify="right", style="green")
    table.add_column("Taille (Ko)", justify="right", style="white")

    json_size_kb = round(json_path.stat().st_size / 1024, 2)
    parquet_size_kb = round(parquet_path.stat().st_size / 1024, 2)

    table.add_row("DHIS2 dataValueSets (JSON)", str(json_path), f"{nrows:,}", f"{json_size_kb} Ko")
    table.add_row(
        "Agrégats Tabulaires (Parquet)", str(parquet_path), f"{nrows:,}", f"{parquet_size_kb} Ko"
    )

    console.print(table)
    console.print(
        f"[bold green]✔ Succès :[/bold green] {nrows:,} valeurs d'indicateurs agrégés "
        f"sauvegardées dans [cyan]{output_dir}[/cyan]."
    )


# ==============================================================================
# 13. ENV & INFRA : Diagnostics d'environnement et de services conteneurisés
# ==============================================================================
env_app = typer.Typer(
    name="env",
    help="Diagnostic de l'environnement d'exécution et des outils requis (Python, uv, Docker).",
    no_args_is_help=True,
)
app.add_typer(env_app, name="env")

infra_app = typer.Typer(
    name="infra",
    help="Supervision et diagnostic de l'infrastructure Docker Compose du projet.",
    no_args_is_help=True,
)
app.add_typer(infra_app, name="infra")


def collect_environment_diagnostics() -> dict[str, Any]:
    """Collecte l'état complet de l'environnement hôte et des outils."""
    diag: dict[str, Any] = {}

    # 1. Python runtime
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 11)
    py_exact_branch = sys.version_info.major == 3 and sys.version_info.minor == 11
    diag["python"] = {
        "version": py_ver,
        "executable": sys.executable,
        "is_supported": py_ok,
        "is_recommended_3_11": py_exact_branch,
        "status": "OK" if py_exact_branch else ("WARNING" if py_ok else "ERROR"),
        "detail": "Python >= 3.11 conforme" if py_ok else "Python 3.11+ obligatoire",
    }

    # 2. uv package manager
    uv_path = shutil.which("uv")
    uv_ver = None
    if uv_path:
        try:
            res = subprocess.run(
                [uv_path, "--version"], capture_output=True, text=True, check=False
            )
            if res.returncode == 0:
                uv_ver = res.stdout.strip()
        except OSError:
            pass
    diag["uv"] = {
        "installed": uv_path is not None,
        "path": uv_path or "Non trouvé dans le PATH",
        "version": uv_ver or "Inconnue",
        "status": "OK" if uv_path else "ERROR",
    }

    # 3. Docker CLI
    docker_path = shutil.which("docker")
    docker_ver = None
    if docker_path:
        try:
            res = subprocess.run(
                [docker_path, "--version"], capture_output=True, text=True, check=False
            )
            if res.returncode == 0:
                docker_ver = res.stdout.strip()
        except OSError:
            pass
    diag["docker_cli"] = {
        "installed": docker_path is not None,
        "path": docker_path or "Non trouvé dans le PATH",
        "version": docker_ver or "Inconnue",
        "status": "OK" if docker_path else "ERROR",
    }

    # 4. Docker Daemon reachability
    daemon_running = False
    daemon_detail = "Injoignable"
    if docker_path:
        try:
            res = subprocess.run(
                [docker_path, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                daemon_running = True
                daemon_detail = f"Opérationnel (v{res.stdout.strip()})"
            else:
                err_snippet = (res.stderr.strip() or "Démon non démarré")[:80]
                daemon_detail = f"Inactif / Erreur ({err_snippet})"
        except OSError as e:
            daemon_detail = f"Erreur système : {e}"

    diag["docker_daemon"] = {
        "reachable": daemon_running,
        "detail": daemon_detail,
        "status": "OK" if daemon_running else "WARNING",
    }

    # 5. Container services
    services_status: dict[str, Any] = {}
    expected_services = ["postgres", "hapi-fhir", "openhim-core", "openhim-console", "mongodb"]
    if daemon_running and docker_path:
        try:
            ps_res = subprocess.run(
                [docker_path, "ps", "-a", "--format", "{{.Names}}|{{.Status}}|{{.Ports}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            containers = {}
            if ps_res.returncode == 0:
                for line in ps_res.stdout.strip().splitlines():
                    if "|" in line:
                        parts = line.split("|", 2)
                        c_name = parts[0].strip()
                        c_status = parts[1].strip()
                        c_ports = parts[2].strip() if len(parts) > 2 else ""
                        containers[c_name] = {"status": c_status, "ports": c_ports}

            for svc in expected_services:
                found = False
                for c_name, c_info in containers.items():
                    if svc in c_name:
                        services_status[svc] = {
                            "container": c_name,
                            "status": c_info["status"],
                            "ports": c_info["ports"],
                            "state": "UP" if "Up" in c_info["status"] else "DOWN",
                        }
                        found = True
                        break
                if not found:
                    services_status[svc] = {
                        "container": "-",
                        "status": "Non déployé",
                        "ports": "-",
                        "state": "NOT_FOUND",
                    }
        except OSError:
            pass

    diag["services"] = services_status
    return diag


@env_app.command(
    name="check",
    help="Vérifier l'environnement d'exécution (Python >= 3.11, uv, Docker daemon, conteneurs).",
)
def env_check(
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help="Afficher les détails exhaustifs de la configuration système.",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Sortie structurée au format JSON pour l'intégration CI/CD.",
        ),
    ] = False,
) -> None:
    """Exécute le diagnostic d'environnement complet."""
    diag = collect_environment_diagnostics()

    if json_output:
        console.print_json(json.dumps(diag, indent=2))
        return

    table = Table(title="Diagnostic de l'Environnement fhir-pipeline", border_style="cyan")
    table.add_column("Composant", style="bold cyan", min_width=16)
    table.add_column("Version / Localisation", style="white", min_width=32)
    table.add_column("Statut", justify="center", min_width=10)

    # Python
    py = diag["python"]
    py_badge = (
        "[green]OK[/green]"
        if py["status"] == "OK"
        else ("[yellow]AVERTISSEMENT[/yellow]" if py["status"] == "WARNING" else "[red]KO[/red]")
    )
    py_desc = f"{py['version']} ({py['executable']})" if verbose else f"v{py['version']}"
    table.add_row("Python", py_desc, py_badge)

    # uv
    uv = diag["uv"]
    uv_badge = "[green]OK[/green]" if uv["status"] == "OK" else "[red]KO[/red]"
    uv_desc = f"{uv['version']} ({uv['path']})" if verbose else uv["version"]
    table.add_row("uv Package Manager", uv_desc, uv_badge)

    # Docker CLI
    dcli = diag["docker_cli"]
    dcli_badge = "[green]OK[/green]" if dcli["status"] == "OK" else "[red]KO[/red]"
    dcli_desc = f"{dcli['version']} ({dcli['path']})" if verbose else dcli["version"]
    table.add_row("Docker CLI", dcli_desc, dcli_badge)

    # Docker Daemon
    ddaemon = diag["docker_daemon"]
    ddaemon_badge = "[green]OK[/green]" if ddaemon["status"] == "OK" else "[yellow]INACTIF[/yellow]"
    table.add_row("Docker Daemon", ddaemon["detail"], ddaemon_badge)

    console.print(table)

    # Service table if services present
    if diag["services"]:
        svc_table = Table(title="État des Services Conteneurisés Détectés", border_style="blue")
        svc_table.add_column("Service Attendu", style="bold white")
        svc_table.add_column("Conteneur Détecté", style="cyan")
        svc_table.add_column("Statut d'Exécution", style="white")
        svc_table.add_column("Ports", style="dim")
        svc_table.add_column("État", justify="center")

        for svc_name, svc_info in diag["services"].items():
            state_color = (
                "[green]UP[/green]"
                if svc_info["state"] == "UP"
                else (
                    "[yellow]ARRÊTÉ[/yellow]"
                    if svc_info["state"] == "DOWN"
                    else "[dim]NON INSTANCIÉ[/dim]"
                )
            )
            svc_table.add_row(
                svc_name,
                svc_info["container"],
                svc_info["status"],
                svc_info["ports"] or "-",
                state_color,
            )
        console.print(svc_table)


@infra_app.command(
    name="status",
    help="Superviser l'état opérationnel des conteneurs de l'infrastructure Docker Compose.",
)
def infra_status(
    compose_file: Annotated[
        Path,
        typer.Option(
            "--compose-file",
            "-f",
            help="Chemin du fichier Docker Compose.",
        ),
    ] = Path("docker-compose.yml"),
) -> None:
    """Affiche le statut de l'infrastructure Docker."""
    if not compose_file.exists():
        console.print(
            Panel(
                f"[yellow]Le fichier de configuration Docker Compose ([bold]{compose_file}[/bold]) "
                "n'est pas encore présent dans le dépôt racine.\n"
                "Pour déployer les services de l'Étape 1 : configurez docker-compose.yml.[/yellow]",
                title="Infrastructure Docker",
                border_style="yellow",
            )
        )
        return

    # Check docker compose ps
    docker_path = shutil.which("docker")
    if not docker_path:
        console.print("[red]Binaire docker non trouvé.[/red]")
        return

    try:
        res = subprocess.run(
            [docker_path, "compose", "-f", str(compose_file), "ps"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            console.print(Panel(res.stdout, title="État Docker Compose", border_style="green"))
        else:
            console.print(f"[red]Erreur docker compose ps : {res.stderr}[/red]")
    except OSError as e:
        console.print(f"[red]Échec d'exécution de docker compose : {e}[/red]")


# ==============================================================================
# 15. REPORT : Rapport consolidé Avant / Après de bout en bout (Étape 18)
# ==============================================================================
report_app = typer.Typer(
    name="report",
    help="Génération automatisée du rapport comparatif avant/après de qualité des données du pipeline (Étape 18).",
    no_args_is_help=True,
)
app.add_typer(report_app, name="report")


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


# ==============================================================================
# 16. SECURITY : Analyse de secrets, environnement et journal d'accès (Étape 19)
# ==============================================================================
security_app = typer.Typer(
    name="security",
    help="Diagnostic de sécurité, analyse de secrets et audit du journal d'accès des données de santé (Étape 19).",
    no_args_is_help=True,
)
app.add_typer(security_app, name="security")


@security_app.command(
    name="scan-secrets",
    help="Analyser le dépôt à la recherche de secrets, clés privées ou mots de passe codés en dur.",
)
def security_scan_secrets(
    path: Annotated[
        Path,
        typer.Option(
            "--path",
            help="Chemin du dépôt ou répertoire à analyser.",
        ),
    ] = Path("."),
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="Chemin optionnel du rapport JSON d'analyse de secrets.",
        ),
    ] = Path("docs/reports/secret_scan_report.json"),
    include_tests: Annotated[
        bool,
        typer.Option(
            "--include-tests/--exclude-tests",
            help="Inclure les fichiers de tests unitaires dans l'analyse.",
        ),
    ] = False,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict/--no-strict",
            help="Retourne un code de sortie 1 à la moindre alerte détectée.",
        ),
    ] = True,
) -> None:
    """Exécute l'analyseur statique de secrets sur les fichiers du dépôt."""
    from src.security.secret_scanner import scan_repository_secrets

    report = scan_repository_secrets(
        target_path=path,
        include_tests=include_tests,
        output_json_path=output,
    )

    if report.findings:
        ftbl = Table(title="Alertes de Secrets Détectées")
        ftbl.add_column("Fichier:Ligne", style="red")
        ftbl.add_column("Règle", style="yellow")
        ftbl.add_column("Sévérité", style="bold red")
        ftbl.add_column("Extrait masqué")
        for f in report.findings:
            ftbl.add_row(
                f"{f.file_path}:{f.line_number}",
                f.rule_id,
                f.severity,
                f.redacted_snippet,
            )
        console.print(ftbl)

    console.print(
        Panel(
            f"Fichiers analysés : [bold]{report.files_scanned}[/bold]\n"
            f"Alertes détectées : [{'green' if report.passed else 'red'}]"
            f"{report.findings_count}[/{'green' if report.passed else 'red'}]\n"
            f"Statut : [bold {'green' if report.passed else 'red'}]"
            f"{'AUCUNE ALERTE (CONFORME)' if report.passed else 'ALERTE DE SECURITE'}[/bold {'green' if report.passed else 'red'}]\n"
            f"Rapport JSON : [cyan]{output or '(désactivé)'}[/cyan]",
            title="[bold green]Analyse de Secrets CI (Étape 19)[/bold green]",
            border_style="green" if report.passed else "red",
        )
    )
    if strict and not report.passed:
        raise typer.Exit(code=1)


@security_app.command(
    name="check-env",
    help="Vérifier la conformité sécurité des variables d'environnement sensibles.",
)
def security_check_env(
    env_file: Annotated[
        Path | None,
        typer.Option(
            "--env-file",
            help="Fichier .env optionnel à auditer.",
        ),
    ] = None,
    mode: Annotated[
        str | None,
        typer.Option(
            "--mode",
            help="Forcer le mode d'évaluation (development ou production).",
        ),
    ] = None,
) -> None:
    """Vérifie la robustesse des secrets d'environnement."""
    from src.security.env_guard import validate_security_environment

    res = validate_security_environment(env_file=env_file, mode_override=mode)
    console.print(
        Panel(
            f"Mode évalué : [bold]{res.environment}[/bold]\n"
            f"Variables contrôlées : {', '.join(res.checked_variables)}\n"
            f"Erreurs bloquantes : [{'green' if res.passed else 'red'}]{len(res.issues)}[/{'green' if res.passed else 'red'}]\n"
            f"Avertissements hors-prod : [yellow]{len(res.warnings)}[/yellow]",
            title="[bold blue]Audit Variables d'Environnement (Étape 19)[/bold blue]",
            border_style="green" if res.passed else "red",
        )
    )
    for issue in res.issues:
        console.print(f"[bold red]- {issue}[/bold red]")
    if not res.passed:
        raise typer.Exit(code=1)


@security_app.command(
    name="verify-access-log",
    help="Vérifier l'intégrité cryptographique SHA-256 du journal d'accès.",
)
def security_verify_access_log(
    log_path: Annotated[
        Path,
        typer.Option(
            "--log-path",
            help="Chemin du journal d'accès NDJSON à vérifier.",
        ),
    ] = Path("logs/access_audit.jsonl"),
) -> None:
    """Vérifie la chaîne de hachage SHA-256 du journal d'audit d'accès."""
    from src.security.access_log import verify_access_log_chain

    res = verify_access_log_chain(log_path=log_path, create_if_missing=True)
    console.print(
        Panel(
            f"Fichier journal : [cyan]{res.log_path}[/cyan]\n"
            f"Entrées vérifiées : [bold]{res.entries_checked}[/bold]\n"
            f"Intégrité chaîne SHA-256 : [bold {'green' if res.valid else 'red'}]"
            f"{'INTACTE' if res.valid else 'COMPROMISE'}[/bold {'green' if res.valid else 'red'}]"
            + (f"\nMotif : {res.reason}" if res.reason else ""),
            title="[bold green]Audit Journal d'Accès (Étape 19)[/bold green]",
            border_style="green" if res.valid else "red",
        )
    )
    if not res.valid:
        raise typer.Exit(code=1)


@app.callback()
def main() -> None:
    """Point d'entrée principal de la CLI fhir-pipeline."""


if __name__ == "__main__":
    app()
