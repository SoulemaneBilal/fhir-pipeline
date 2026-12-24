"""Package CLI modulaire du pipeline FHIR Togo.

Ce package remplace l'ancien module monolithique ``src.cli`` (4 455 lignes)
par un assemblage de sous-commandes organisées par domaine fonctionnel.

Le point d'entrée Typer ``app`` est assemblé dans :mod:`src.cli.main` et
ré-exporté ici pour préserver la compatibilité avec l'entrée ``pipeline =
"src.cli:app"`` déclarée dans ``pyproject.toml``.

La fonction utilitaire ``collect_environment_diagnostics`` (diagnostic
d'environnement, commande ``env check``) et toutes les sous-commandes
Typer (``raw_app``, ``bronze_app``, ``ig_app``, etc.) sont ré-exportées
ici pour maintenir la rétrocompatibilité avec les tests existants qui
importaient directement depuis l'ancien module monolithique ``src.cli``.
"""

from src.cli.commands.bronze import bronze_app
from src.cli.commands.canonical import canonical_app
from src.cli.commands.degradation import degradation_app
from src.cli.commands.env import collect_environment_diagnostics, env_app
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
from src.cli.main import app

__all__ = [
    "app",
    "collect_environment_diagnostics",
    "raw_app",
    "bronze_app",
    "silver_app",
    "matching_app",
    "canonical_app",
    "terminology_app",
    "reference_app",
    "ig_app",
    "fhir_app",
    "omop_app",
    "export_ai_app",
    "degradation_app",
    "generation_app",
    "env_app",
    "infra_app",
    "report_app",
    "security_app",
]
