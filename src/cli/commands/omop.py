"""Commandes CLI du domaine OMOP Transformation et chargement vers OMOP CDM 5.4.

Fournit les commandes ``omop init``, ``omop transform`` et ``omop dqd``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal, cast

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

omop_app = typer.Typer(
    name="omop",
    help="Transformation ETL et chargement vers l'entrepôt relationnel OMOP CDM 5.4.",
    no_args_is_help=True,
)

console = Console()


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
