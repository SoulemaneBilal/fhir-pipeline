"""Déploiement DDL et chargement OMOP CDM 5.4 vers PostgreSQL 15 (`omop_cdm`, ADR D-05)."""

from __future__ import annotations

import csv
import io
import logging
import os
import shutil
import subprocess
from typing import TYPE_CHECKING, Any

from src.omop_etl.ddl import DEFAULT_POSTGRES_DDL_PATH, load_postgres_ddl_sql

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)


def _build_psql_prefix(
    db_name: str,
    user: str,
    host: str,
    port: int,
    docker_container: str | None,
) -> list[str]:
    """Construit le préfixe de commande `psql` (natif ou via `docker exec`)."""
    if docker_container and shutil.which("docker"):
        return [
            "docker",
            "exec",
            "-i",
            docker_container,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            user,
            "-d",
            db_name,
        ]
    return [
        "psql",
        "-v",
        "ON_ERROR_STOP=1",
        "-h",
        host,
        "-p",
        str(port),
        "-U",
        user,
        "-d",
        db_name,
    ]


class PostgresOmopLoader:
    """Pilote PostgreSQL sans dépendance Python tierce supplémentaire (`psql` ou `docker exec`)."""

    def __init__(
        self,
        db_name: str | None = None,
        user: str | None = None,
        password: str | None = None,
        host: str | None = None,
        port: int | None = None,
        docker_container: str | None = "fhir-postgres",
    ) -> None:
        self.db_name = db_name or os.environ.get("OMOP_DB", "omop_cdm")
        self.user = user or os.environ.get("POSTGRES_USER", "pipeline_admin")
        self.password = password or os.environ.get("POSTGRES_PASSWORD", "")
        self.host = host or os.environ.get("POSTGRES_HOST", "localhost")
        self.port = port or int(os.environ.get("POSTGRES_PORT", "5432"))
        self.docker_container = docker_container

    def _run_psql(self, sql_input: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
        use_docker = False
        if self.docker_container and shutil.which("docker"):
            probe = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Running}}", self.docker_container],
                capture_output=True,
                text=True,
                check=False,
            )
            use_docker = probe.returncode == 0 and probe.stdout.strip() == "true"

        cmd = _build_psql_prefix(
            db_name=self.db_name,
            user=self.user,
            host=self.host,
            port=self.port,
            docker_container=self.docker_container if use_docker else None,
        )
        env = dict(os.environ)
        if self.password:
            env["PGPASSWORD"] = self.password
        return subprocess.run(
            cmd,
            input=sql_input,
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=timeout,
        )

    def is_available(self) -> bool:
        """Vérifie si l'instance PostgreSQL `omop_cdm` répond à `SELECT 1;`."""
        try:
            res = self._run_psql("SELECT 1;", timeout=10)
            return res.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def init_schema(
        self,
        ddl_path: Path = DEFAULT_POSTGRES_DDL_PATH,
        drop_existing: bool = False,
    ) -> tuple[bool, str]:
        """Déploie `docker/postgres/omop_cdm_54_ddl.sql` dans PostgreSQL `omop_cdm`."""
        ddl_sql = load_postgres_ddl_sql(ddl_path)
        prefix = (
            "DROP SCHEMA IF EXISTS cdm54 CASCADE;\nDROP SCHEMA IF EXISTS vocab CASCADE;\n"
            if drop_existing
            else ""
        )
        res = self._run_psql(prefix + ddl_sql)
        return res.returncode == 0, (res.stderr or res.stdout).strip()

    def load_table_rows(
        self,
        schema_table: str,
        rows: list[dict[str, Any]],
    ) -> tuple[bool, str]:
        """Charge une liste de lignes dans PostgreSQL via `COPY ... FROM STDIN WITH CSV HEADER`."""
        if not rows:
            return True, "0 ligne"
        columns = list(rows[0].keys())
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=columns)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if v is None else str(v)) for k, v in r.items()})

        cols_sql = ", ".join(columns)
        sql_script = (
            f"TRUNCATE TABLE {schema_table} CASCADE;\n"
            f"COPY {schema_table} ({cols_sql}) FROM STDIN WITH (FORMAT csv, HEADER true, NULL '');\n"
            f"{buf.getvalue()}\\.\n"
        )
        res = self._run_psql(sql_script)
        return res.returncode == 0, (res.stderr or res.stdout).strip()
