"""Commandes CLI du domaine FHIR Génération des ressources FHIR R4 et chargement OpenHIM / HAPI.

Fournit les commandes ``fhir generate``, ``fhir validate``, ``fhir load`` et ``fhir export-dhis2``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal, cast

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

fhir_app = typer.Typer(
    name="fhir",
    help="Génération des ressources FHIR R4, validation HL7 et chargement HAPI FHIR / OpenHIM.",
    no_args_is_help=True,
)

console = Console()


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
