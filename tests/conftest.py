"""Fixtures Pytest partagées pour la suite de tests."""

import os
from pathlib import Path

import pytest

# Neutralisation déterministe des séquences ANSI Rich/Typer dans CliRunner
# (évite le découpage de '--option' par Rich sous GITHUB_ACTIONS=true + TERM=xterm).
os.environ["TERM"] = "dumb"
os.environ["NO_COLOR"] = "1"
os.environ["COLUMNS"] = "120"
os.environ.pop("FORCE_COLOR", None)
os.environ.pop("PY_COLORS", None)


@pytest.fixture(scope="session")
def project_root() -> Path:
    """Renvoie le chemin racine absolu du projet."""
    return Path(__file__).resolve().parent.parent


@pytest.fixture
def sample_seed() -> int:
    """Graine pseudo-aléatoire fixe pour les tests de déterminisme."""
    return 42
