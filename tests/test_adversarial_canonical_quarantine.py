"""Adversarial stress-testing suite for Milestone 2 Quarantine Engine (Étape 9).

Empirical challenger harness designed to aggressively probe:
1. Non-blocking invariant (INV-06): parameter corruption, bad types, circular structures,
   objects raising exceptions in __str__, None, empty strings.
2. Parquet lakehouse queries with DuckDB: SQL group-by, filtering, JSON extraction (->>),
   diacritics preservation, and empty 0-row parquet table querying.
3. Persistence robustness: deep nested directories, directory vs file target, idempotent repeated
   writes, multi-threaded concurrency, and PyArrow schema fidelity.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import TYPE_CHECKING, Any

import duckdb
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from src.canonical_model.quarantine import (
    CANONICAL_QUARANTINE_SCHEMA,
    VAL_ERR_CLINICAL_CONSISTENCY,
    VAL_ERR_GEOGRAPHY,
    VAL_ERR_PYDANTIC,
    QuarantineManager,
)

if TYPE_CHECKING:
    from pathlib import Path


class HostileObjectWithBadStr:
    """Adversarial object whose __str__ raises an exception."""

    def __str__(self) -> str:
        raise RuntimeError("Hostile __str__ bomb triggered!")


# ==============================================================================
# 1. NON-BLOCKING INVARIANT (INV-06) ADVERSARIAL STRESS HARNESS
# ==============================================================================


class TestNonBlockingInvariantINV06:
    """Stress tests probing whether QuarantineManager.record_failure ever raises unhandled exceptions."""

    def test_record_failure_with_none_and_empty_strings(self) -> None:
        """Verify record_failure survives None and empty strings for required fields."""
        mgr = QuarantineManager()
        # Should not raise
        rec = mgr.record_failure(
            entity_type=None,  # type: ignore[arg-type]
            source_file="",
            source_row=None,
            source_id=None,
            error_code="",
            error_message="",
            raw_data="",
        )
        assert len(mgr) == 1
        assert rec.entity_type == "UnknownEntity"
        assert rec.source_file == "unknown"
        assert rec.error_code == VAL_ERR_PYDANTIC
        assert rec.raw_data == "{}"

    def test_record_failure_with_negative_source_row(self) -> None:
        """Verify negative source_row is normalized to None without halting."""
        mgr = QuarantineManager()
        rec = mgr.record_failure("Patient", "test.parquet", source_row=-99)
        assert len(mgr) == 1
        assert rec.source_row is None

    def test_record_failure_with_invalid_quarantined_at(self) -> None:
        """Verify non-ISO or numeric quarantined_at is safely replaced with current UTC datetime."""
        mgr = QuarantineManager()
        rec1 = mgr.record_failure("Patient", "test.parquet", quarantined_at="garbage-timestamp")
        rec2 = mgr.record_failure("Patient", "test.parquet", quarantined_at=1731000000)  # type: ignore[arg-type]
        assert len(mgr) == 2
        assert isinstance(rec1.quarantined_at, datetime)
        assert isinstance(rec2.quarantined_at, datetime)

    def test_record_failure_with_exception_objects_as_arguments(self) -> None:
        """Verify passing Exception instances as arguments does not halt execution."""
        mgr = QuarantineManager()
        rec = mgr.record_failure(
            entity_type=RuntimeError("boom_entity"),  # type: ignore[arg-type]
            source_file=ValueError("bad_file"),  # type: ignore[arg-type]
            source_row=TypeError("bad_row"),  # type: ignore[arg-type]
            error_code=Exception("bad_code"),  # type: ignore[arg-type]
            error_message=KeyError("bad_msg"),  # type: ignore[arg-type]
            raw_data=Exception("bad_raw"),  # type: ignore[arg-type]
        )
        assert len(mgr) == 1
        assert "boom_entity" in rec.entity_type
        assert "bad_file" in rec.source_file

    def test_record_failure_flaw_bool_as_source_row(self) -> None:
        """VULNERABILITY PROBE: In Python, bool is a subclass of int.
        Under Pydantic strict mode, bool is rejected for int fields.
        Because QuarantineManager's fallback checks `isinstance(source_row, int)`,
        passing source_row=True or False exposes whether the fallback fails to catch bools.
        """
        mgr = QuarantineManager()
        # This probe demonstrates whether record_failure halts on boolean source_row
        try:
            rec_true = mgr.record_failure("Patient", "test.parquet", source_row=True)  # type: ignore[arg-type]
            rec_false = mgr.record_failure("Patient", "test.parquet", source_row=False)  # type: ignore[arg-type]
        except ValidationError as exc:
            # Empirical Challenger documents this vulnerability
            pytest.fail(
                f"VULNERABILITY CONFIRMED: record_failure halted with ValidationError on source_row=True: {exc}"
            )
        assert len(mgr) == 2
        assert rec_true.source_row is None
        assert rec_false.source_row is None

    def test_record_failure_flaw_non_str_quarantine_id(self) -> None:
        """VULNERABILITY PROBE: Passing a non-string truthy quarantine_id (e.g. integer or UUID object).
        QuarantineManager's fallback does `quarantine_id or str(uuid.uuid4())`, which passes
        the raw int/UUID into QuarantineRecord, raising ValidationError under strict mode.
        """
        mgr = QuarantineManager()
        try:
            rec = mgr.record_failure("Patient", "test.parquet", quarantine_id=12345)  # type: ignore[arg-type]
        except ValidationError as exc:
            pytest.fail(
                f"VULNERABILITY CONFIRMED: record_failure halted with ValidationError on non-str quarantine_id: {exc}"
            )
        assert len(mgr) == 1
        assert isinstance(rec.quarantine_id, str)
        assert rec.quarantine_id == "12345"

    def test_record_failure_flaw_circular_raw_data(self) -> None:
        """VULNERABILITY PROBE: Passing a dict with circular reference to raw_data.
        QuarantineManager's fallback does `json.dumps(raw_data)`, raising unhandled ValueError.
        """
        mgr = QuarantineManager()
        circular: dict[str, Any] = {}
        circular["self"] = circular
        try:
            rec = mgr.record_failure("Patient", "test.parquet", raw_data=circular)
        except ValueError as exc:
            pytest.fail(
                f"VULNERABILITY CONFIRMED: record_failure halted with ValueError on circular raw_data: {exc}"
            )
        assert len(mgr) == 1
        assert "unserializable_raw_data" in rec.raw_data or "{}" in rec.raw_data

    def test_record_failure_hostile_str_object_catastrophe_resilience(self) -> None:
        """Verify passing hostile objects whose __str__ raises does not halt record_failure."""

        class HostileStr:
            def __str__(self) -> str:
                raise RuntimeError("Hostile __str__ bomb")

        mgr = QuarantineManager()
        rec = mgr.record_failure("Patient", HostileStr())  # type: ignore[arg-type]
        assert len(mgr) == 1
        assert rec.source_file == "unknown"


# ==============================================================================
# 2. DUCKDB LAKEHOUSE QUERIES COMPATIBILITY
# ==============================================================================


class TestDuckDBLakehouseQueries:
    """Stress tests verifying DuckDB analytical queries over canonical_quarantine.parquet."""

    def test_duckdb_group_by_and_filtering(self, tmp_path: Path) -> None:
        """Verify DuckDB SQL aggregations, group-by, and where filtering."""
        parquet_file = tmp_path / "canonical_quarantine.parquet"
        mgr = QuarantineManager(default_path=parquet_file)

        mgr.record_failure(
            entity_type="Patient",
            source_file="patients.parquet",
            source_row=1,
            error_code=VAL_ERR_PYDANTIC,
            raw_data={"patient_id": "P1", "age": 25},
        )
        mgr.record_failure(
            entity_type="Patient",
            source_file="patients.parquet",
            source_row=2,
            error_code=VAL_ERR_PYDANTIC,
            raw_data={"patient_id": "P2", "age": 30},
        )
        mgr.record_failure(
            entity_type="Grossesse",
            source_file="smi.parquet",
            source_row=3,
            error_code=VAL_ERR_CLINICAL_CONSISTENCY,
            raw_data={"pregnancy_id": "G1", "gestational_weeks": 20},
        )
        mgr.record_failure(
            entity_type="Structure",
            source_file="fosa.parquet",
            source_row=None,
            error_code=VAL_ERR_GEOGRAPHY,
            raw_data={"facility_id": "F1"},
        )
        mgr.save()

        con = duckdb.connect()

        # Group By
        df_group = con.execute(f"""
            SELECT entity_type, count(*) as count
            FROM '{parquet_file}'
            GROUP BY entity_type
            ORDER BY count DESC, entity_type ASC
        """).fetchall()
        assert df_group == [("Patient", 2), ("Grossesse", 1), ("Structure", 1)]

        # Filtering
        df_filter = con.execute(f"""
            SELECT count(*)
            FROM '{parquet_file}'
            WHERE error_code = '{VAL_ERR_PYDANTIC}'
        """).fetchone()
        assert df_filter is not None and df_filter[0] == 2

    def test_duckdb_json_extraction_operators(self, tmp_path: Path) -> None:
        """Verify DuckDB JSON extraction operators (->> and ->) work across nested structures."""
        parquet_file = tmp_path / "canonical_quarantine.parquet"
        mgr = QuarantineManager(default_path=parquet_file)

        mgr.record_failure(
            entity_type="Patient",
            source_file="patients.parquet",
            source_row=10,
            source_id="P-99",
            raw_data={
                "patient_id": "P-99",
                "nom": "Koffi-Éwé",
                "vitals": {"systolic": 120, "diastolic": 80},
                "tags": ["urgent", "maternite"],
            },
        )
        mgr.save()

        con = duckdb.connect()
        res = con.execute(f"""
            SELECT
                raw_data->>'patient_id' as pid,
                raw_data->>'nom' as nom,
                CAST(raw_data->'vitals'->>'systolic' AS INTEGER) as sys,
                raw_data->'tags'->>0 as first_tag
            FROM '{parquet_file}'
        """).fetchone()
        assert res is not None
        assert res[0] == "P-99"
        assert res[1] == "Koffi-Éwé"
        assert res[2] == 120
        assert res[3] == "urgent"

    def test_duckdb_queries_on_empty_quarantine_parquet(self, tmp_path: Path) -> None:
        """Verify DuckDB executes analytical queries over a 0-row Parquet file without schema errors."""
        parquet_file = tmp_path / "empty_quarantine.parquet"
        mgr = QuarantineManager(default_path=parquet_file)
        saved_count = mgr.save()
        assert saved_count == 0

        con = duckdb.connect()
        res = con.execute(f"""
            SELECT
                entity_type,
                count(*) as cnt,
                raw_data->>'patient_id' as pid
            FROM '{parquet_file}'
            GROUP BY entity_type, raw_data->>'patient_id'
        """).fetchall()
        assert res == []

    def test_duckdb_flaw_unparseable_raw_string(self, tmp_path: Path) -> None:
        """VULNERABILITY PROBE: When a non-JSON string is passed to raw_data,
        QuarantineRecord stores it as valid JSON wrapping {"raw_content": val}.
        DuckDB's `raw_data->>'field'` operator evaluates to NULL, and raw_content is preserved.
        """
        parquet_file = tmp_path / "broken_json.parquet"
        mgr = QuarantineManager(default_path=parquet_file)
        mgr.record_failure(
            "Patient", "patients.parquet", raw_data="UNPARSEABLE RAW CSV LINE;FIELD1;FIELD2"
        )
        mgr.save()

        con = duckdb.connect()
        # Verify DuckDB JSON extraction succeeds without InvalidInputException
        res = con.execute(
            f"SELECT raw_data->>'field', raw_data->>'raw_content' FROM '{parquet_file}'"
        ).fetchall()
        assert len(res) == 1
        assert res[0][0] is None
        assert "UNPARSEABLE RAW CSV LINE" in res[0][1]


# ==============================================================================
# 3. IDEMPOTENT, NESTED AND CONCURRENT PERSISTENCE HARNESS
# ==============================================================================


class TestPersistenceRobustness:
    """Stress tests probing directory handling, idempotence, and concurrent writes."""

    def test_deep_nested_directory_creation(self, tmp_path: Path) -> None:
        """Verify save() creates deeply nested non-existent directory trees."""
        deep_file = tmp_path / "a" / "b" / "c" / "d" / "e" / "canonical_quarantine.parquet"
        mgr = QuarantineManager(default_path=deep_file)
        mgr.record_failure("Patient", "source.parquet", source_row=1)
        count = mgr.save()
        assert count == 1
        assert deep_file.exists()
        assert deep_file.with_suffix(".jsonl").exists()

    def test_save_target_as_directory_path(self, tmp_path: Path) -> None:
        """Verify passing directory path without filename creates canonical_quarantine.parquet inside."""
        dir_target = tmp_path / "custom_quarantine_dir"
        mgr = QuarantineManager()
        mgr.record_failure("Patient", "source.parquet", source_row=2)
        count = mgr.save(path=dir_target)
        assert count == 1
        expected_file = dir_target / "canonical_quarantine.parquet"
        assert expected_file.exists()

    def test_save_idempotence_and_size_invariance(self, tmp_path: Path) -> None:
        """Verify repeated saves of unchanged records produce identical byte sizes and row counts."""
        target = tmp_path / "idempotent.parquet"
        mgr = QuarantineManager(default_path=target)
        mgr.record_failure("Patient", "p.parquet", source_row=10, error_message="msg")

        mgr.save()
        size_1 = target.stat().st_size
        t1 = pq.read_table(target)
        assert t1.num_rows == 1

        mgr.save()
        size_2 = target.stat().st_size
        t2 = pq.read_table(target)
        assert t2.num_rows == 1

        assert size_1 == size_2

    def test_schema_fidelity_0_row_and_roundtrip(self, tmp_path: Path) -> None:
        """Verify PyArrow table schema fidelity on 0-row and populated files."""
        empty_target = tmp_path / "schema_empty.parquet"
        mgr = QuarantineManager(default_path=empty_target)
        mgr.save()

        table = pq.read_table(empty_target)
        assert table.schema == CANONICAL_QUARANTINE_SCHEMA

    def test_multithreaded_concurrent_record_failure(self) -> None:
        """Verify thread-safety of record accumulation across concurrent threads."""
        mgr = QuarantineManager()
        num_threads = 8
        records_per_thread = 50

        def worker(thread_idx: int) -> None:
            for i in range(records_per_thread):
                mgr.record_failure(
                    entity_type=f"Entity_{thread_idx}",
                    source_file=f"file_{thread_idx}.parquet",
                    source_row=i,
                    error_message=f"Thread {thread_idx} record {i}",
                )

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(num_threads)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        assert len(mgr) == num_threads * records_per_thread
        assert len(mgr.records) == num_threads * records_per_thread
