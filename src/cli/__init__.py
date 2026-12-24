"""Package CLI modulaire du pipeline FHIR Togo.

Ce package remplace l'ancien module monolithique ``src.cli`` (4 455 lignes)
par un assemblage de sous-commandes organisées par domaine fonctionnel.

Le point d'entrée Typer ``app`` est assemblé dans :mod:`src.cli.main` et
ré-exporté ici pour préserver la compatibilité avec l'entrée ``pipeline =
"src.cli:app"`` déclarée dans ``pyproject.toml``.

La fonction utilitaire ``collect_environment_diagnostics`` (diagnostic
d'environnement, commande ``env check``) est ré-exportée depuis
:mod:`src.cli.commands.env` pour maintenir la rétrocompatibilité avec les
tests existants.
"""

from src.cli.commands.env import collect_environment_diagnostics
from src.cli.main import app

__all__ = ["app", "collect_environment_diagnostics"]
