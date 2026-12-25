"""Commandes CLI du domaine IG Guide d'implémentation FHIR Togo et profils Shorthand.

Fournit les commandes ``ig build``, ``ig validate`` et ``ig publish``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ig_app = typer.Typer(
    name="ig",
    help="Guide d'implémentation FHIR Togo, profils Shorthand (FSH) et publication SUSHI.",
    no_args_is_help=True,
)

console = Console()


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


@ig_app.command(
    name="check-valuesets-parity",
    help="Vérifier la parité des ValueSets entre ig/fsh-generated/ (définitions SUSHI) et terminology/valuesets/ (expansions complètes).",
)
def ig_check_valuesets_parity(
    strict: Annotated[
        bool,
        typer.Option(
            "--strict/--no-strict",
            help="Retourne un code de sortie 1 en cas de divergence de parité.",
        ),
    ] = True,
) -> None:
    """Vérifie que les ValueSets sont cohérents entre les définitions SUSHI et les expansions terminologiques."""
    from rich.panel import Panel
    from rich.table import Table

    from src.ig.valueset_parity import check_all_value_sets

    console.print(
        "[bold blue][IG][/bold blue] Vérification de parité des ValueSets "
        "(ig/fsh-generated/ ↔ terminology/valuesets/)..."
    )

    result = check_all_value_sets()

    table = Table(title="Parité des ValueSets FHIR (Togo IG)")
    table.add_column("Vérification", style="cyan")
    table.add_column("Statut", justify="center", style="bold")
    table.add_column("Détail", style="white")

    presence_ok = len(result["presence_errors"]) == 0
    metadata_ok = len(result["metadata_errors"]) == 0
    codes_ok = len(result["codes_errors"]) == 0

    table.add_row(
        "Présence (7 ValueSets)",
        "[green]OK[/green]" if presence_ok else "[red]ÉCHEC[/red]",
        f"{result['total_value_sets']} ValueSets attendus dans les deux dossiers"
        if presence_ok
        else "; ".join(result["presence_errors"]),
    )
    table.add_row(
        "Métadonnées (name, title, url, status, version)",
        "[green]OK[/green]" if metadata_ok else "[red]ÉCHEC[/red]",
        "Identiques dans les deux dossiers"
        if metadata_ok
        else "; ".join(result["metadata_errors"][:5]),
    )
    table.add_row(
        "Codes & système CodeSystem",
        "[green]OK[/green]" if codes_ok else "[red]ÉCHEC[/red]",
        "Codes et systèmes cohérents" if codes_ok else "; ".join(result["codes_errors"][:5]),
    )
    console.print(table)

    if result["compliant"]:
        console.print(
            Panel(
                f"[bold green]✓ Parité des ValueSets confirmée.[/bold green]\n"
                f"{result['total_value_sets']} ValueSets vérifiés sans divergence.",
                title="[bold green]Parité ValueSets : CONFORME[/bold green]",
                border_style="green",
            )
        )
    else:
        console.print(
            Panel(
                f"[bold red]✗ Divergences de parité détectées ({result['total_errors']} erreur(s)).[/bold red]\n"
                + "\n".join(f"• {e}" for e in result["errors"]),
                title="[bold red]Parité ValueSets : NON CONFORME[/bold red]",
                border_style="red",
            )
        )
        if strict:
            raise typer.Exit(code=1)
