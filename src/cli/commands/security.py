"""Commandes CLI du domaine SECURITY Analyse de secrets, environnement et journal d'accès.

Fournit les commandes ``security scan-secrets``, ``security check-env`` et
``security verify-access-log``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

security_app = typer.Typer(
    name="security",
    help="Diagnostic de sécurité, analyse de secrets et audit du journal d'accès des données de santé (Étape 19).",
    no_args_is_help=True,
)

console = Console()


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
