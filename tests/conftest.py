"""Fixtures et configuration partagée pour la suite de tests pytest.

Définit des marqueurs de skip automatique pour les tests qui nécessitent des
ressources générées par le pipeline (SUSHI, DDL SQL, vocabulaire Athena,
Bundles FHIR validés) et qui ne sont pas produites dans un environnement CI
sans exécution préalable complète.

Ces skipifs évitent les échecs d'import/collecte quand les fichiers de données
ne sont pas encore générés (première exécution CI, dépôt cloné, etc.).
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Ressources requises par certains tests (générées par le pipeline ou SUSHI)
# ---------------------------------------------------------------------------

IG_RESOURCES_DIR = PROJECT_ROOT / "ig" / "fsh-generated" / "resources"
OMOP_DDL_PATH = PROJECT_ROOT / "docker" / "postgres" / "omop_cdm_54_ddl.sql"
OMOP_VOCAB_DIR = PROJECT_ROOT / "data" / "terminology_cache"
OMOP_VOCAB_SAMPLE = PROJECT_ROOT / "terminology" / "sample_vocabularies.parquet"
FHIR_VALIDATED_DIR = PROJECT_ROOT / "data" / "gold" / "fhir" / "validated"

IG_RESOURCES_AVAILABLE = IG_RESOURCES_DIR.exists() and any(
    IG_RESOURCES_DIR.glob("StructureDefinition-*.json")
)
OMOP_DDL_AVAILABLE = OMOP_DDL_PATH.exists()
OMOP_VOCAB_AVAILABLE = OMOP_VOCAB_DIR.exists() or OMOP_VOCAB_SAMPLE.exists()
FHIR_VALIDATED_AVAILABLE = FHIR_VALIDATED_DIR.exists() and any(FHIR_VALIDATED_DIR.glob("*.json"))


def pytest_collection_modifyitems(
    session: pytest.Session, config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Marque comme 'skip' les tests qui requièrent des ressources absentes.

    Cela évite les échecs de collecte quand les fichiers générés par SUSHI,
    le DDL SQL OMOP, le vocabulaire Athena ou les Bundles FHIR validés
    n'existent pas encore (ex. première exécution CI).
    """
    skip_ig = pytest.mark.skip(reason="Ressources IG/FSH non générées (SUSHI non exécuté)")
    skip_omop_ddl = pytest.mark.skip(reason="DDL OMOP CDM 5.4 non généré")
    skip_omop_vocab = pytest.mark.skip(reason="Vocabulaire Athena non généré")
    skip_fhir_validated = pytest.mark.skip(reason="Bundles FHIR validés non générés")

    for item in items:
        # Tests IG/FSH : nécessitent des StructureDefinitions compilées
        if (
            "test_ig_profiles" in item.nodeid
            or "test_ig_adversarial" in item.nodeid
            or "test_ig_builder" in item.nodeid
            or "test_ig_validator" in item.nodeid
        ) and not IG_RESOURCES_AVAILABLE:
            item.add_marker(skip_ig)

        # Tests OMOP DDL : nécessitent le fichier SQL
        if "test_omop_etl" in item.nodeid and not OMOP_DDL_AVAILABLE:
            item.add_marker(skip_omop_ddl)
        if "test_omop_etl" in item.nodeid and not OMOP_VOCAB_AVAILABLE:
            item.add_marker(skip_omop_vocab)

        # Tests FHIR validés : nécessitent les Bundles validés
        if (
            "test_cli_fhir" in item.nodeid
            or "test_cli_validation" in item.nodeid
            or "test_fhir_transform" in item.nodeid
            or "test_loading_openhie" in item.nodeid
        ) and not FHIR_VALIDATED_AVAILABLE:
            item.add_marker(skip_fhir_validated)
