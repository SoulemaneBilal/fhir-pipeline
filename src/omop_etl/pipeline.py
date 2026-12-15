"""Orchestrateur principal de l'ETL FHIR R4 vers OMOP CDM 5.4 (Étape 15)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from src.omop_etl.audit import (
    audit_referential_integrity,
    compute_concept_zero_metrics,
    generate_omop_etl_reports,
)
from src.omop_etl.ddl import (
    DEFAULT_OMOP_CONFIG_PATH,
    DEFAULT_POSTGRES_DDL_PATH,
    init_duckdb_omop_schema,
    load_omop_mapping_config,
)
from src.omop_etl.postgres_loader import PostgresOmopLoader
from src.omop_etl.schemas import OmopEtlSummary, OmopMappingConfig
from src.omop_etl.transformer import transform_fhir_to_omop
from src.omop_etl.vocab import (
    DEFAULT_ATHENA_CACHE_DIR,
    DEFAULT_SAMPLE_VOCAB_PATH,
    OmopVocabularyLookup,
)

logger = logging.getLogger(__name__)

DEFAULT_VALIDATED_FHIR_DIR: Path = Path("data/gold/fhir/validated")
DEFAULT_OMOP_OUTPUT_DIR: Path = Path("data/gold/omop")
DEFAULT_REPORT_DIR: Path = Path("docs/reports")


def _insert_rows_duckdb(
    con: duckdb.DuckDBPyConnection,
    schema_table: str,
    rows: list[dict[str, Any]],
) -> None:
    """Insère de manière déterministe une liste de dictionnaires dans une table DuckDB."""
    con.execute(f"DELETE FROM {schema_table};")
    if not rows:
        return
    cols = list(rows[0].keys())
    placeholders = ", ".join(["?"] * len(cols))
    cols_sql = ", ".join(cols)
    values = [tuple(r[c] for c in cols) for r in rows]
    con.executemany(
        f"INSERT INTO {schema_table} ({cols_sql}) VALUES ({placeholders});",
        values,
    )


def _export_duckdb_table_to_parquet(
    con: duckdb.DuckDBPyConnection,
    schema_table: str,
    target_path: Path,
) -> None:
    """Exporte une table DuckDB en fichier Parquet SNAPPY déterministe."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    escaped_path = str(target_path).replace("'", "''")
    con.execute(
        f"COPY (SELECT * FROM {schema_table}) TO '{escaped_path}' "
        "(FORMAT PARQUET, COMPRESSION SNAPPY);"
    )


def _build_vocab_table_rows(
    vocab: OmopVocabularyLookup,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Normalise les tables `vocab.concept`, `vocab.concept_relationship`, `vocab.concept_synonym`."""
    concept_rows = [
        {
            "concept_id": int(c["concept_id"]),
            "concept_name": str(c.get("concept_name") or "")[:255],
            "domain_id": str(c.get("domain_id") or "Unknown")[:20],
            "vocabulary_id": str(c.get("vocabulary_id") or "Unknown")[:20],
            "concept_class_id": str(c.get("concept_class_id") or "Clinical Finding")[:20],
            "standard_concept": str(c["standard_concept"])[:1]
            if c.get("standard_concept")
            else None,
            "concept_code": str(c.get("concept_code") or "")[:50],
            "valid_start_date": str(c.get("valid_start_date") or "1970-01-01")[:10],
            "valid_end_date": str(c.get("valid_end_date") or "2099-12-31")[:10],
            "invalid_reason": str(c["invalid_reason"])[:1] if c.get("invalid_reason") else None,
        }
        for c in sorted(vocab.concepts, key=lambda x: int(x["concept_id"]))
    ]

    rel_seen: set[tuple[int, int, str]] = set()
    rel_rows: list[dict[str, Any]] = []
    for r in vocab.relationships:
        key = (int(r["concept_id_1"]), int(r["concept_id_2"]), str(r.get("relationship_id") or ""))
        if key in rel_seen:
            continue
        rel_seen.add(key)
        rel_rows.append(
            {
                "concept_id_1": key[0],
                "concept_id_2": key[1],
                "relationship_id": key[2][:20],
                "valid_start_date": str(r.get("valid_start_date") or "1970-01-01")[:10],
                "valid_end_date": str(r.get("valid_end_date") or "2099-12-31")[:10],
                "invalid_reason": str(r["invalid_reason"])[:1] if r.get("invalid_reason") else None,
            }
        )
    rel_rows.sort(key=lambda x: (x["concept_id_1"], x["concept_id_2"], x["relationship_id"]))

    syn_rows = [
        {
            "concept_id": int(s["concept_id"]),
            "concept_synonym_name": str(s.get("concept_synonym_name") or "")[:1000],
            "language_concept_id": int(s.get("language_concept_id") or 4180186),
        }
        for s in sorted(
            vocab.synonyms,
            key=lambda x: (int(x["concept_id"]), str(x.get("concept_synonym_name") or "")),
        )
    ]
    return concept_rows, rel_rows, syn_rows


class OmopEtlPipeline:
    """Pipeline ETL complet FHIR R4 -> OMOP CDM 5.4 (DuckDB + Parquet + PostgreSQL optionnel)."""

    def __init__(
        self,
        config: OmopMappingConfig | None = None,
        config_path: Path = DEFAULT_OMOP_CONFIG_PATH,
        ddl_path: Path = DEFAULT_POSTGRES_DDL_PATH,
    ) -> None:
        self.config = config if config is not None else load_omop_mapping_config(config_path)
        self.ddl_path = Path(ddl_path)

    def run(
        self,
        validated_dir: Path = DEFAULT_VALIDATED_FHIR_DIR,
        output_dir: Path = DEFAULT_OMOP_OUTPUT_DIR,
        vocab_dir: Path = DEFAULT_ATHENA_CACHE_DIR,
        fallback_vocab_sample: Path = DEFAULT_SAMPLE_VOCAB_PATH,
        report_dir: Path | None = DEFAULT_REPORT_DIR,
        target: Literal["duckdb", "postgres", "both"] = "duckdb",
        immunization_procedure_trace: bool | None = None,
        dry_run: bool = False,
    ) -> OmopEtlSummary:
        """Exécute l'ETL complet, l'audit FK SQL, l'export Parquet et les rapports."""
        vocab = OmopVocabularyLookup.load(
            vocab_dir=vocab_dir,
            fallback_sample=fallback_vocab_sample,
        )
        dataset = transform_fhir_to_omop(
            validated_dir=validated_dir,
            vocab=vocab,
            config=self.config,
            immunization_procedure_trace=immunization_procedure_trace,
        )

        out_path = Path(output_dir)
        db_target: str | Path = ":memory:" if dry_run else (out_path / "omop_cdm.duckdb")

        if not dry_run:
            out_path.mkdir(parents=True, exist_ok=True)

        init_duckdb_omop_schema(
            db_path=Path(db_target) if isinstance(db_target, Path) else Path(":memory:"),
            ddl_path=self.ddl_path,
            drop_existing=not dry_run,
        )

        con = duckdb.connect(str(db_target))
        try:
            if dry_run:
                from src.omop_etl.ddl import _strip_fk_for_duckdb, load_postgres_ddl_sql

                con.execute(_strip_fk_for_duckdb(load_postgres_ddl_sql(self.ddl_path)))

            # 1. Chargement vocabulaires dans vocab.*
            concept_rows, rel_rows, syn_rows = _build_vocab_table_rows(vocab)
            _insert_rows_duckdb(con, "vocab.concept", concept_rows)
            _insert_rows_duckdb(con, "vocab.concept_relationship", rel_rows)
            _insert_rows_duckdb(con, "vocab.concept_synonym", syn_rows)

            # 2. Chargement tables cliniques dans cdm54.*
            clinical_order = (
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
            table_counts: dict[str, int] = {}
            for tbl_name in clinical_order:
                rows = dataset.tables.get(tbl_name, [])
                _insert_rows_duckdb(con, f"cdm54.{tbl_name}", rows)
                table_counts[tbl_name] = int(
                    con.execute(f"SELECT COUNT(*) FROM cdm54.{tbl_name};").fetchone()[0]  # type: ignore[index]
                )

            # 3. Audit SQL intégrité référentielle et % concept 0 par domaine
            ref_report = audit_referential_integrity(con)
            concept_metrics, overall_zero_rate = compute_concept_zero_metrics(con)

            # 4. Vérification comptes OMOP == comptes FHIR attendus
            exp = dataset.expected_fhir_counts
            counts_match = (
                table_counts["care_site"] == exp["care_site"]
                and table_counts["person"] == exp["person"]
                and table_counts["observation_period"] == exp["observation_period"]
                and table_counts["visit_occurrence"] == exp["visit_occurrence"]
                and table_counts["condition_occurrence"] == exp["condition_occurrence"]
                and (table_counts["measurement"] + table_counts["observation"])
                == exp["measurement_plus_observation"]
                and table_counts["drug_exposure"] == exp["drug_exposure"]
                and table_counts["procedure_occurrence"] == exp["procedure_occurrence"]
            )

            # 5. Vérification étanchéité INV-04 : aucun MeasureReport dans les tables cliniques
            dhis2_leaked = sum(
                1 for row in dataset.crosswalk if row.get("fhir_resource_type") == "MeasureReport"
            )

            # 6. Export Parquet déterministe (tables OMOP + gold_dhis2_indicators.parquet + crosswalk)
            dhis2_parquet_path: Path | None = None
            if not dry_run:
                for tbl_name in clinical_order:
                    _export_duckdb_table_to_parquet(
                        con, f"cdm54.{tbl_name}", out_path / f"{tbl_name}.parquet"
                    )
                _export_duckdb_table_to_parquet(con, "vocab.concept", out_path / "concept.parquet")
                _export_duckdb_table_to_parquet(
                    con, "vocab.concept_relationship", out_path / "concept_relationship.parquet"
                )

                # Crosswalk traçabilité OMOP <-> FHIR
                cw_schema = pa.schema(
                    [
                        ("omop_table", pa.string()),
                        ("omop_id", pa.int64()),
                        ("fhir_resource_type", pa.string()),
                        ("fhir_id", pa.string()),
                    ]
                )
                pq.write_table(
                    pa.Table.from_pylist(dataset.crosswalk, schema=cw_schema),
                    out_path / "omop_id_crosswalk.parquet",
                    compression="snappy",
                )

                # Isolation stricte des agrégats DHIS2 (INV-04)
                dhis2_schema = pa.schema(
                    [
                        ("measure_report_fhir_id", pa.string()),
                        ("district_code", pa.string()),
                        ("period", pa.string()),
                        ("period_start", pa.string()),
                        ("period_end", pa.string()),
                        ("data_element_id", pa.string()),
                        ("data_element_name", pa.string()),
                        ("value", pa.int64()),
                    ]
                )
                dhis2_parquet_path = out_path / "gold_dhis2_indicators.parquet"
                pq.write_table(
                    pa.Table.from_pylist(dataset.dhis2_indicators, schema=dhis2_schema),
                    dhis2_parquet_path,
                    compression="snappy",
                )
        finally:
            con.close()

        # 7. Chargement PostgreSQL optionnel (ADR D-05)
        postgres_loaded = False
        if not dry_run and target in {"postgres", "both"}:
            pg = PostgresOmopLoader()
            if pg.is_available():
                ok_ddl, _ = pg.init_schema(ddl_path=self.ddl_path, drop_existing=False)
                if ok_ddl:
                    ok_all = True
                    for tbl_name, rows in (
                        ("vocab.concept", concept_rows),
                        ("vocab.concept_relationship", rel_rows),
                        ("vocab.concept_synonym", syn_rows),
                    ):
                        ok_t, _ = pg.load_table_rows(tbl_name, rows)
                        ok_all = ok_all and ok_t
                    for tbl_name in clinical_order:
                        ok_t, _ = pg.load_table_rows(
                            f"cdm54.{tbl_name}", dataset.tables.get(tbl_name, [])
                        )
                        ok_all = ok_all and ok_t
                    postgres_loaded = ok_all
            else:
                logger.warning(
                    "PostgreSQL (omop_cdm) non joignable : chargement PostgreSQL ignoré (target=%s).",
                    target,
                )

        summary = OmopEtlSummary(
            table_counts=table_counts,
            expected_fhir_counts=exp,
            counts_match=counts_match,
            dhis2_isolated_count=len(dataset.dhis2_indicators),
            dhis2_leaked_in_clinical=dhis2_leaked,
            referential_integrity=ref_report,
            concept_metrics=concept_metrics,
            overall_concept_zero_rate=overall_zero_rate,
            duckdb_path=None if dry_run else (out_path / "omop_cdm.duckdb"),
            dhis2_parquet_path=dhis2_parquet_path,
            postgres_loaded=postgres_loaded,
            dry_run=dry_run,
        )

        if not dry_run and report_dir is not None:
            md_path, json_path = generate_omop_etl_reports(summary, Path(report_dir))
            summary.report_md_path = md_path
            summary.report_json_path = json_path

        logger.info(
            "ETL OMOP CDM 5.4 terminé : person=%d, visits=%d, conditions=%d, meas=%d, "
            "drugs=%d, procs=%d, dhis2_isoles=%d, concept_0=%.2f%%, fk_orphans=%d.",
            table_counts["person"],
            table_counts["visit_occurrence"],
            table_counts["condition_occurrence"],
            table_counts["measurement"],
            table_counts["drug_exposure"],
            table_counts["procedure_occurrence"],
            len(dataset.dhis2_indicators),
            overall_zero_rate,
            ref_report.total_orphans,
        )
        return summary


def run_omop_etl_pipeline(
    validated_dir: Path = DEFAULT_VALIDATED_FHIR_DIR,
    output_dir: Path = DEFAULT_OMOP_OUTPUT_DIR,
    vocab_dir: Path = DEFAULT_ATHENA_CACHE_DIR,
    config_path: Path = DEFAULT_OMOP_CONFIG_PATH,
    report_dir: Path | None = DEFAULT_REPORT_DIR,
    target: Literal["duckdb", "postgres", "both"] = "duckdb",
    immunization_procedure_trace: bool | None = None,
    dry_run: bool = False,
) -> OmopEtlSummary:
    """Point d'entrée fonctionnel du pipeline ETL FHIR R4 -> OMOP CDM 5.4."""
    pipeline = OmopEtlPipeline(config_path=config_path)
    return pipeline.run(
        validated_dir=validated_dir,
        output_dir=output_dir,
        vocab_dir=vocab_dir,
        report_dir=report_dir,
        target=target,
        immunization_procedure_trace=immunization_procedure_trace,
        dry_run=dry_run,
    )
