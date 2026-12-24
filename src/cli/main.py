"""Assemblage de l'application Typer CLI fhir-pipeline.

Ce module crée l'instance racine ``app`` et enregistre toutes les
sous-commandes organisées par domaine (raw, bronze, silver, matching,
canonical, terminology, reference, ig, fhir, omop, export-ai, degradation,
generation, env, infra, report, security).

"""

from __future__ import annotations

import typer

from src.cli.commands.bronze import bronze_app
from src.cli.commands.canonical import canonical_app
from src.cli.commands.degradation import degradation_app
from src.cli.commands.env import env_app
from src.cli.commands.export_ai import export_ai_app
from src.cli.commands.fhir import fhir_app
from src.cli.commands.generation import generation_app
from src.cli.commands.ig import ig_app
from src.cli.commands.infra import infra_app
from src.cli.commands.matching import matching_app
from src.cli.commands.omop import omop_app
from src.cli.commands.raw import raw_app
from src.cli.commands.reference import reference_app
from src.cli.commands.report import report_app
from src.cli.commands.security import security_app
from src.cli.commands.silver import silver_app
from src.cli.commands.terminology import terminology_app

app = typer.Typer(
    name="fhir-pipeline",
    help=(
        "Pipeline de standardisation et d'interopérabilité de données de santé (Togo) : "
        "sources fragmentées vers FHIR R4, OpenHIE, OMOP CDM 5.4 et Parquet pour l'IA."
    ),
    no_args_is_help=True,
)

# Enregistrement des sous-commandes par domaine (ordre d'affichage dans --help)
app.add_typer(raw_app, name="raw")
app.add_typer(bronze_app, name="bronze")
app.add_typer(silver_app, name="silver")
app.add_typer(matching_app, name="matching")
app.add_typer(canonical_app, name="canonical")
app.add_typer(terminology_app, name="terminology")
app.add_typer(reference_app, name="reference")
app.add_typer(ig_app, name="ig")
app.add_typer(fhir_app, name="fhir")
app.add_typer(omop_app, name="omop")
app.add_typer(export_ai_app, name="export-ai")
app.add_typer(degradation_app, name="degradation")
app.add_typer(generation_app, name="generation")
app.add_typer(env_app, name="env")
app.add_typer(infra_app, name="infra")
app.add_typer(report_app, name="report")
app.add_typer(security_app, name="security")


@app.callback()
def main() -> None:
    """Point d'entrée principal de la CLI fhir-pipeline."""
    # Aucun traitement global ici ; chaque sous-commande gère sa propre logique.
    pass
