"""Empirical Challenger adversarial test suite for Milestone 2 Quarantine Engine.

Adversarially probes:
1. Invariant INV-06 guarantee under extreme hostile objects and fuzzing across all 9 parameters.
2. Full spectrum of Togo Unicode characters (Ewe, Kabiye, French diacritics) preservation.
3. Numeric boundary cases (NaN, Inf, negative ints, 0 preservation, int64 max).
4. PyArrow Parquet schema compliance (nullability, types, zero-row and multi-row).
5. DuckDB Lakehouse SQL queryability (aggregations, filters, JSON extraction, nested access).
6. JSONL audit mirror synchronization and valid serialization.
"""

from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING, Any

import duckdb
import pyarrow.parquet as pq
import pytest

from src.canonical_model.quarantine import (
    VAL_ERR_CLINICAL_CONSISTENCY,
    VAL_ERR_GEOGRAPHY,
    VAL_ERR_PYDANTIC,
    QuarantineManager,
    QuarantineRecord,
)

if TYPE_CHECKING:
    from pathlib import Path

# ==============================================================================
# Hostile Objects for Extreme Stress Testing
# ==============================================================================


class HostileStrBomb:
    """Adversarial object whose __str__ and __repr__ raise exceptions."""

    def __str__(self) -> str:
        raise RuntimeError("Hostile __str__ bomb exploded!")

    def __repr__(self) -> str:
        raise RuntimeError("Hostile __repr__ bomb exploded!")


class HostileBoolBomb:
    """Adversarial object whose __bool__ raises an exception."""

    def __bool__(self) -> bool:
        raise RuntimeError("Hostile __bool__ bomb exploded!")


class HostileComparisonBomb:
    """Adversarial object whose __eq__ and __hash__ raise exceptions."""

    def __eq__(self, other: object) -> bool:
        raise RuntimeError("Hostile __eq__ bomb exploded!")

    def __hash__(self) -> int:
        raise RuntimeError("Hostile __hash__ bomb exploded!")


class HostileAttrBomb:
    """Adversarial object whose __getattr__ raises exceptions."""

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"Hostile __getattr__ bomb on {name}!")


# ==============================================================================
# 1. Parameter Type Fuzzing & Hostile Object Resilience (INV-06)
# ==============================================================================


class TestHostileObjectResilience:
    """Probes whether record_failure can survive any combination of hostile objects."""

    @pytest.mark.parametrize(
        "arg_name",
        [
            "entity_type",
            "source_file",
            "source_row",
            "source_id",
            "error_code",
            "error_message",
            "raw_data",
            "quarantine_id",
            "quarantined_at",
        ],
    )
    def test_single_arg_hostile_str_bomb(self, arg_name: str) -> None:
        """Verify record_failure survives when any individual argument raises on __str__."""
        mgr = QuarantineManager()
        kwargs: dict[str, Any] = {
            "entity_type": "Patient",
            "source_file": "file.parquet",
            arg_name: HostileStrBomb(),
        }
        rec = mgr.record_failure(**kwargs)
        assert isinstance(rec, QuarantineRecord)
        assert len(mgr) == 1

    @pytest.mark.parametrize(
        "arg_name",
        [
            "entity_type",
            "source_file",
            "source_row",
            "source_id",
            "error_code",
            "error_message",
            "raw_data",
            "quarantine_id",
            "quarantined_at",
        ],
    )
    def test_single_arg_hostile_bool_bomb(self, arg_name: str) -> None:
        """Verify record_failure survives when any individual argument raises on __bool__."""
        mgr = QuarantineManager()
        kwargs: dict[str, Any] = {
            "entity_type": "Patient",
            "source_file": "file.parquet",
            arg_name: HostileBoolBomb(),
        }
        rec = mgr.record_failure(**kwargs)
        assert isinstance(rec, QuarantineRecord)
        assert len(mgr) == 1

    def test_all_arguments_hostile_simultaneously(self) -> None:
        """Verify catastrophic resilience when EVERY argument is a hostile object simultaneously."""
        mgr = QuarantineManager()
        rec = mgr.record_failure(
            entity_type=HostileStrBomb(),  # type: ignore[arg-type]
            source_file=HostileStrBomb(),  # type: ignore[arg-type]
            source_row=HostileStrBomb(),  # type: ignore[arg-type]
            source_id=HostileStrBomb(),  # type: ignore[arg-type]
            error_code=HostileStrBomb(),  # type: ignore[arg-type]
            error_message=HostileStrBomb(),  # type: ignore[arg-type]
            raw_data=HostileStrBomb(),  # type: ignore[arg-type]
            quarantine_id=HostileStrBomb(),  # type: ignore[arg-type]
            quarantined_at=HostileStrBomb(),  # type: ignore[arg-type]
        )
        assert isinstance(rec, QuarantineRecord)
        assert len(mgr) == 1
        assert rec.entity_type == "UnknownEntity"
        assert rec.source_file == "unknown"
        assert rec.source_row is None
        assert rec.source_id is None
        assert rec.error_code == VAL_ERR_PYDANTIC


class TestParameterFuzzing:
    """Exhaustive boundary testing of parameter inputs."""

    def test_source_row_boundaries(self) -> None:
        """Verify source_row edge cases: 0 is kept, negatives/floats/booleans are None, int64 max is kept."""
        mgr = QuarantineManager()

        # 0 must be preserved as 0, not converted to None!
        r0 = mgr.record_failure("Patient", "p.parquet", source_row=0)
        assert r0.source_row == 0

        # Positive int preserved
        r_pos = mgr.record_failure("Patient", "p.parquet", source_row=100)
        assert r_pos.source_row == 100

        # Int64 max (2**63 - 1) preserved
        r_max = mgr.record_failure("Patient", "p.parquet", source_row=2**63 - 1)
        assert r_max.source_row == 2**63 - 1

        # Negatives -> None
        assert mgr.record_failure("Patient", "p.parquet", source_row=-1).source_row is None
        assert mgr.record_failure("Patient", "p.parquet", source_row=-9999).source_row is None

        # Booleans -> None
        assert mgr.record_failure("Patient", "p.parquet", source_row=True).source_row is None  # type: ignore[arg-type]
        assert mgr.record_failure("Patient", "p.parquet", source_row=False).source_row is None  # type: ignore[arg-type]

        # Floats & Special IEEE 754 -> None
        assert (
            mgr.record_failure("Patient", "p.parquet", source_row=float("nan")).source_row is None
        )  # type: ignore[arg-type]
        assert (
            mgr.record_failure("Patient", "p.parquet", source_row=float("inf")).source_row is None
        )  # type: ignore[arg-type]
        assert (
            mgr.record_failure("Patient", "p.parquet", source_row=-float("inf")).source_row is None
        )  # type: ignore[arg-type]
        assert mgr.record_failure("Patient", "p.parquet", source_row=1.5).source_row is None  # type: ignore[arg-type]

        # Strings & Objects -> None
        assert mgr.record_failure("Patient", "p.parquet", source_row="123").source_row is None  # type: ignore[arg-type]

    def test_quarantine_id_boundaries(self) -> None:
        """Verify quarantine_id normalization: UUID string, int string, boolean fallback."""
        mgr = QuarantineManager()

        # Custom UUID string preserved
        custom_uuid = str(uuid.uuid4())
        assert (
            mgr.record_failure("Patient", "p.parquet", quarantine_id=custom_uuid).quarantine_id
            == custom_uuid
        )

        # Integer coerced to string
        assert (
            mgr.record_failure("Patient", "p.parquet", quarantine_id=98765).quarantine_id  # type: ignore[arg-type]
            == "98765"
        )

        # UUID object coerced to string
        uid_obj = uuid.uuid4()
        assert (
            mgr.record_failure("Patient", "p.parquet", quarantine_id=uid_obj).quarantine_id  # type: ignore[arg-type]
            == str(uid_obj)
        )

        # Booleans generate fresh UUID string
        rec_t = mgr.record_failure("Patient", "p.parquet", quarantine_id=True)  # type: ignore[arg-type]
        assert uuid.UUID(rec_t.quarantine_id)

        rec_f = mgr.record_failure("Patient", "p.parquet", quarantine_id=False)  # type: ignore[arg-type]
        assert uuid.UUID(rec_f.quarantine_id)

        # Empty string generates fresh UUID string
        rec_empty = mgr.record_failure("Patient", "p.parquet", quarantine_id="")
        assert uuid.UUID(rec_empty.quarantine_id)

        # Whitespace string on happy path is preserved as non-empty string
        rec_ws = mgr.record_failure("Patient", "p.parquet", quarantine_id="   ")
        assert rec_ws.quarantine_id == "   "

        # Whitespace string on fallback path (e.g. invalid source_row) is normalized to UUID
        rec_ws_fallback = mgr.record_failure(
            "Patient",
            "p.parquet",
            source_row="bad_row",
            quarantine_id="   ",  # type: ignore[arg-type]
        )
        assert uuid.UUID(rec_ws_fallback.quarantine_id)

    def test_raw_data_exotic_structures(self) -> None:
        """Verify raw_data handles infinite generators, hostile values, circular refs, and bytes."""
        mgr = QuarantineManager()

        # Circular reference
        circ: dict[str, Any] = {}
        circ["self"] = circ
        r_circ = mgr.record_failure("Patient", "p.parquet", raw_data=circ)
        assert "unserializable_raw_data" in r_circ.raw_data

        # Dict with hostile value raising in str()
        r_hostile = mgr.record_failure("Patient", "p.parquet", raw_data={"bad": HostileStrBomb()})
        assert "unserializable_raw_data" in r_hostile.raw_data

        # Generator object
        def gen() -> Any:
            while True:
                yield 1

        r_gen = mgr.record_failure("Patient", "p.parquet", raw_data=gen())
        assert "raw_content" in r_gen.raw_data

        # Byte array
        r_bytes = mgr.record_failure("Patient", "p.parquet", raw_data=b"byte_data\x00\xff")  # type: ignore[arg-type]
        assert "raw_content" in r_bytes.raw_data

        # Dict with NaN and Inf
        r_nan = mgr.record_failure(
            "Patient", "p.parquet", raw_data={"val": float("nan"), "inf": float("inf")}
        )
        assert "NaN" in r_nan.raw_data
        assert "Infinity" in r_nan.raw_data


# ==============================================================================
# 2. Extreme Togo Unicode Diacritics (Ewe, Kabiye, French)
# ==============================================================================


class TestTogoUnicodePreservation:
    """Stress tests verifying full fidelity of Togolese special characters across the engine."""

    def test_ewe_and_kabiye_alphabets_in_all_attributes(self, tmp_path: Path) -> None:
        """Test characters: ɖ/Ɖ, ŋ/Ŋ, ɔ/Ɔ, ɛ/Ɛ, ƒ/Ƒ, ʋ/Ʋ, ɣ/Ɣ, Ɩ/ɩ, Ʊ/ʊ, ñ/Ñ."""
        parquet_file = tmp_path / "quarantine_togo.parquet"
        mgr = QuarantineManager(default_path=parquet_file)

        raw_payload = {
            "ewe_chars": "ɖ Ɖ ŋ Ŋ ɔ Ɔ ɛ Ɛ ƒ Ƒ ʋ Ʋ ɣ Ɣ",
            "kabiye_chars": "Ɩ ɩ Ʊ ʊ ñ Ñ",
            "names": ["Koffi Ɖagba", "Afíwa Ŋgɔgbe", "Kabyɛ̀ Tchitchao"],
            "nested": {
                "district": "Kozah / Kozah-Sud / Ɩɩ",
                "region": "Région de la Kara (Kabyɛ̀)",
                "notes": "Santé de la mère et de l'enfant (SMI) - Lomé Golfe Ɖ",
            },
        }

        rec = mgr.record_failure(
            entity_type="Patiɛnt-Èwé",
            source_file="données_santé_togo_2026_kara_kabyɛ̀.parquet",
            source_row=42,
            source_id="TG-LOMÉ-ƉAGBA-44",
            error_code=VAL_ERR_CLINICAL_CONSISTENCY,
            error_message="Échec d'adhérence: le patient ŋgɔgbe n'a pas reçu le vaccin Ʋac-1",
            raw_data=raw_payload,
        )

        assert "ɖ" in rec.raw_data
        assert "Ɩ" in rec.raw_data
        assert "Ʊ" in rec.raw_data

        mgr.save()

        # PyArrow fidelity
        tbl = pq.read_table(parquet_file)
        row = tbl.to_pylist()[0]
        assert row["entity_type"] == "Patiɛnt-Èwé"
        assert row["source_id"] == "TG-LOMÉ-ƉAGBA-44"
        assert "ŋgɔgbe" in row["error_message"]

        # DuckDB extraction
        con = duckdb.connect()
        res = con.execute(f"""
            SELECT
                entity_type,
                source_id,
                raw_data->>'ewe_chars' as ewe,
                raw_data->>'kabiye_chars' as kab,
                raw_data->'names'->>0 as name0,
                raw_data->'nested'->>'district' as dist
            FROM '{parquet_file}'
        """).fetchone()

        assert res is not None
        assert res[0] == "Patiɛnt-Èwé"
        assert res[1] == "TG-LOMÉ-ƉAGBA-44"
        assert res[2] == "ɖ Ɖ ŋ Ŋ ɔ Ɔ ɛ Ɛ ƒ Ƒ ʋ Ʋ ɣ Ɣ"
        assert res[3] == "Ɩ ɩ Ʊ ʊ ñ Ñ"
        assert res[4] == "Koffi Ɖagba"
        assert res[5] == "Kozah / Kozah-Sud / Ɩɩ"


# ==============================================================================
# 3. DuckDB Lakehouse Analytical Compatibility & PyArrow Schema
# ==============================================================================


class TestDuckDBLakehouseAnalyticalSuite:
    """Stress tests probing DuckDB queries, filtering, aggregations, and edge cases."""

    def test_comprehensive_analytical_queries(self, tmp_path: Path) -> None:
        """Verify DuckDB SQL analytical operations on a heterogeneous quarantine dataset."""
        parquet_file = tmp_path / "lakehouse_quarantine.parquet"
        mgr = QuarantineManager(default_path=parquet_file)

        # 1. Normal record with nested json
        mgr.record_failure(
            "Patient",
            "patients.parquet",
            source_row=10,
            source_id="P1",
            raw_data={"key": "val1", "nested": {"inner": 42}},
        )
        # 2. Boolean source_row fallback
        mgr.record_failure(
            "Patient",
            "patients.parquet",
            source_row=True,
            raw_data={"key": "val2"},  # type: ignore[arg-type]
        )
        # 3. Circular dict fallback
        c: dict[str, Any] = {}
        c["self"] = c
        mgr.record_failure("Patient", "patients.parquet", raw_data=c)
        # 4. Hostile object fallback
        mgr.record_failure("Patient", HostileStrBomb(), raw_data={"key": "val4"})  # type: ignore[arg-type]
        # 5. Unparseable raw CSV line
        mgr.record_failure("Grossesse", "smi.csv", raw_data="MALFORMED;CSV;LINE;123")
        # 6. Togo characters
        mgr.record_failure(
            "Consultation",
            "fosa.parquet",
            source_id="TG-Ɖ-1",
            error_code=VAL_ERR_CLINICAL_CONSISTENCY,
            raw_data={"nom": "Koffi Ɖagba", "village": "Kabyɛ̀ Ʊ"},
        )
        # 7. NaN / Inf in JSON
        mgr.record_failure(
            "Observation",
            "obs.parquet",
            raw_data={"nan_val": float("nan"), "inf_val": float("inf")},
        )
        # 8. Empty raw_data
        mgr.record_failure("Structure", "fosa.parquet", raw_data="")
        # 9. source_row = 0
        mgr.record_failure("Immunization", "imm.parquet", source_row=0, raw_data={"dose": 1})
        # 10. Null bytes in strings
        mgr.record_failure(
            "Patient",
            "null_bytes.parquet",
            source_row=99,
            error_message="err\x00msg",
            raw_data={"sub": "data\x00value"},
        )

        saved = mgr.save()
        assert saved == 10

        con = duckdb.connect()

        # Query 1: Total record count
        tot = con.execute(f"SELECT count(*) FROM '{parquet_file}'").fetchone()[0]
        assert tot == 10

        # Query 2: Null source_rows count
        null_rows = con.execute(
            f"SELECT count(*) FROM '{parquet_file}' WHERE source_row IS NULL"
        ).fetchone()[0]
        assert null_rows >= 6

        # Query 3: Entity type grouping
        groups = con.execute(
            f"SELECT entity_type, count(*) FROM '{parquet_file}' GROUP BY entity_type ORDER BY count(*) DESC"
        ).fetchall()
        assert ("Patient", 5) in groups

        # Query 4: JSON field extraction
        json_keys = con.execute(
            f"SELECT raw_data->>'key' FROM '{parquet_file}' WHERE raw_data->>'key' IS NOT NULL"
        ).fetchall()
        assert ("val1",) in json_keys
        assert ("val2",) in json_keys
        assert ("val4",) in json_keys

        # Query 5: Nested JSON extraction
        nested_res = con.execute(
            f"SELECT CAST(raw_data->'nested'->>'inner' AS INTEGER) FROM '{parquet_file}' WHERE (raw_data->'nested') IS NOT NULL"
        ).fetchone()[0]
        assert nested_res == 42

        # Query 6: Togo Unicode extraction
        togo_res = con.execute(
            f"SELECT raw_data->>'nom', raw_data->>'village' FROM '{parquet_file}' WHERE source_id = 'TG-Ɖ-1'"
        ).fetchone()
        assert togo_res == ("Koffi Ɖagba", "Kabyɛ̀ Ʊ")

        # Query 7: Unparseable CSV raw_content extraction
        csv_res = con.execute(
            f"SELECT raw_data->>'raw_content' FROM '{parquet_file}' WHERE entity_type = 'Grossesse'"
        ).fetchone()[0]
        assert csv_res == "MALFORMED;CSV;LINE;123"

        # Query 8: NaN extraction
        nan_res = con.execute(
            f"SELECT raw_data->>'nan_val', raw_data->>'inf_val' FROM '{parquet_file}' WHERE entity_type = 'Observation'"
        ).fetchone()
        assert nan_res == ("NaN", "Infinity")

        # Query 9: source_row = 0 preservation
        zero_res = con.execute(
            f"SELECT source_row FROM '{parquet_file}' WHERE entity_type = 'Immunization'"
        ).fetchone()[0]
        assert zero_res == 0

        # Query 10: Null bytes extraction
        null_byte_res = con.execute(
            f"SELECT error_message, raw_data->>'sub' FROM '{parquet_file}' WHERE source_file = 'null_bytes.parquet'"
        ).fetchone()
        assert null_byte_res == ("err\x00msg", "data\x00value")

    def test_jsonl_mirror_file_integrity(self, tmp_path: Path) -> None:
        """Verify JSONL mirror file contains valid JSON per line and matches Parquet row count."""
        parquet_file = tmp_path / "mirror_test.parquet"
        mgr = QuarantineManager(default_path=parquet_file)

        mgr.record_failure("Patient", "p.parquet", source_row=1, raw_data={"a": 1})
        mgr.record_failure(
            "Structure",
            "s.parquet",
            source_row=None,
            error_code=VAL_ERR_GEOGRAPHY,
            raw_data={"b": "Koffi Ɖagba"},
        )
        mgr.save()

        jsonl_file = parquet_file.with_suffix(".jsonl")
        assert jsonl_file.exists()

        lines = jsonl_file.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 2

        for line in lines:
            parsed = json.loads(line)
            assert "quarantine_id" in parsed
            assert "raw_data" in parsed
            assert "quarantined_at" in parsed
