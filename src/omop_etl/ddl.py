"""Initialisation du schéma OMOP CDM 5.4 (DuckDB analytique et DDL PostgreSQL ADR D-05)."""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import yaml

from src.omop_etl.schemas import OmopMappingConfig

logger = logging.getLogger(__name__)

DEFAULT_OMOP_CONFIG_PATH: Path = Path("config/omop_mapping_rules.yaml")
DEFAULT_POSTGRES_DDL_PATH: Path = Path("docker/postgres/omop_cdm_54_ddl.sql")
DEFAULT_DUCKDB_OMOP_PATH: Path = Path("data/gold/omop/omop_cdm.duckdb")

CLINICAL_OMOP_TABLES: tuple[str, ...] = (
    "location",
    "care_site",
    "cdm_source",
    "person",
    "observation_period",
    "visit_occurrence",
    "condition_occurrence",
    "measurement",
    "observation",
    "drug_exposure",
    "procedure_occurrence",
)

VOCAB_OMOP_TABLES: tuple[str, ...] = (
    "concept",
    "concept_relationship",
    "concept_synonym",
    "vocabulary",
    "domain",
)


def load_omop_mapping_config(
    config_path: Path = DEFAULT_OMOP_CONFIG_PATH,
) -> OmopMappingConfig:
    """Charge et valide le catalogue YAML des règles de mapping OMOP CDM 5.4."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Configuration OMOP introuvable : {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Fichier YAML OMOP invalide : {path}")
    return OmopMappingConfig.model_validate(raw)


def load_postgres_ddl_sql(ddl_path: Path = DEFAULT_POSTGRES_DDL_PATH) -> str:
    """Lit le script DDL SQL officiel OMOP CDM 5.4 pour PostgreSQL (`cdm54` et `vocab`)."""
    path = Path(ddl_path)
    if not path.exists():
        raise FileNotFoundError(f"Script DDL OMOP CDM 5.4 introuvable : {path}")
    return path.read_text(encoding="utf-8")


def _strip_fk_for_duckdb(ddl_sql: str) -> str:
    """Adapte les clauses `REFERENCES ...` inline PostgreSQL pour l'exécution dans DuckDB."""
    import re

    return re.sub(
        r"\s+REFERENCES\s+[a-z0-9_.]+\([a-z0-9_]+\)",
        "",
        ddl_sql,
        flags=re.IGNORECASE,
    )


def init_duckdb_omop_schema(
    db_path: Path = DEFAULT_DUCKDB_OMOP_PATH,
    ddl_path: Path = DEFAULT_POSTGRES_DDL_PATH,
    drop_existing: bool = False,
) -> list[str]:
    """Initialise les schémas `vocab` et `cdm54` OMOP CDM 5.4 dans DuckDB.

    Args:
        db_path: Chemin vers le fichier DuckDB local (ou `:memory:`).
        ddl_path: Chemin vers le DDL SQL canonique.
        drop_existing: Si True, supprime et recrée les schémas `cdm54` et `vocab`.

    Returns:
        Liste triée des tables créées (`schema.table`).
    """
    path = Path(db_path)
    if str(db_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    ddl_sql = _strip_fk_for_duckdb(load_postgres_ddl_sql(ddl_path))

    con = duckdb.connect(str(db_path))
    try:
        if drop_existing:
            con.execute("DROP SCHEMA IF EXISTS cdm54 CASCADE;")
            con.execute("DROP SCHEMA IF EXISTS vocab CASCADE;")
        con.execute(ddl_sql)
        rows = con.execute(
            """
            SELECT table_schema || '.' || table_name AS full_name
            FROM information_schema.tables
            WHERE table_schema IN ('cdm54', 'vocab')
            ORDER BY full_name
            """
        ).fetchall()
        tables = [str(r[0]) for r in rows]
        logger.info("Schéma OMOP CDM 5.4 initialisé dans %s (%d tables).", db_path, len(tables))
        return tables
    finally:
        con.close()
