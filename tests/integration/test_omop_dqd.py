"""Tests automatisés pour Achilles et le Data Quality Dashboard OMOP CDM 5.4 (Étape 16)."""

from __future__ import annotations

import datetime as dt
import json
import os
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from typer.testing import CliRunner

from src.cli import app
from src.omop_etl.achilles import run_achilles
from src.omop_etl.ddl import init_duckdb_omop_schema
from src.omop_etl.dqd import (
    DEFAULT_DQD_CONFIG_PATH,
    DEFAULT_OMOP_DUCKDB_PATH,
    load_omop_dqd_config,
    run_omop_dqd,
)
from src.omop_etl.vocab import OmopVocabularyLookup

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()


def _build_synthetic_omop_db(db_path: Path) -> Path:
    """Construit une base DuckDB OMOP CDM 5.4 synthétique propre pour tests unitaires."""
    init_duckdb_omop_schema(db_path)
    con = duckdb.connect(str(db_path))
    try:
        vocab = OmopVocabularyLookup.load()

        # Chargement vocab.concept (clinique + concepts structurels)
        con.executemany(
            """
            INSERT INTO vocab.concept VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    int(c["concept_id"]),
                    str(c.get("concept_name") or ""),
                    str(c.get("domain_id") or "Observation"),
                    str(c.get("vocabulary_id") or "LOCAL"),
                    str(c.get("concept_class_id") or "Clinical Finding"),
                    c.get("standard_concept"),
                    str(c.get("concept_code") or ""),
                    dt.date.fromisoformat(str(c.get("valid_start_date") or "1970-01-01")),
                    dt.date.fromisoformat(str(c.get("valid_end_date") or "2099-12-31")),
                    c.get("invalid_reason"),
                )
                for c in vocab.concepts
            ],
        )

        # cdm_source
        con.execute(
            """
            INSERT INTO cdm54.cdm_source VALUES (
                'Togo Test CDM', 'TG_TEST', 'MSHP Test', 'Synthetic unit test DB',
                'https://example.org', 'etl-v1', DATE '2025-12-31', DATE '2025-12-31',
                'v5.4', 756265, 'Athena Togo Mock v1.0'
            )
            """
        )

        # location & care_site
        con.execute(
            """
            INSERT INTO cdm54.location VALUES
            (1, 'Lomé', NULL, 'Lomé', 'Maritime', NULL, 'Golfe', 'TG-MAR-GOL', 4075697, 'Togo', 6.13, 1.22)
            """
        )
        con.execute(
            """
            INSERT INTO cdm54.care_site VALUES
            (1, 'CHU Sylvanus Olympio', 8717, 1, 'CHU-SO', 'CHU')
            """
        )

        # 2 patients : 1 homme (8507), 1 femme (8532)
        con.execute(
            """
            INSERT INTO cdm54.person VALUES
            (1, 8507, 1990, 5, 10, TIMESTAMP '1990-05-10 00:00:00', 0, 0, 1, NULL, 1, 'P-001', 'male', 0, NULL, 0, NULL, 0),
            (2, 8532, 1995, 8, 20, TIMESTAMP '1995-08-20 00:00:00', 0, 0, 1, NULL, 1, 'P-002', 'female', 0, NULL, 0, NULL, 0)
            """
        )

        # observation_period couvrant tous les événements
        con.execute(
            """
            INSERT INTO cdm54.observation_period VALUES
            (1, 1, DATE '2025-02-01', DATE '2025-06-15', 32817),
            (2, 2, DATE '2025-03-01', DATE '2025-07-20', 32817)
            """
        )

        # visit_occurrence
        con.execute(
            """
            INSERT INTO cdm54.visit_occurrence VALUES
            (1, 1, 9202, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:00:00', DATE '2025-02-01', TIMESTAMP '2025-02-01 10:00:00', 32827, NULL, 1, 'AMB', 0, 0, NULL, 0, NULL, NULL),
            (2, 2, 9201, DATE '2025-03-01', TIMESTAMP '2025-03-01 08:00:00', DATE '2025-03-03', TIMESTAMP '2025-03-03 14:00:00', 32827, NULL, 1, 'IMP', 0, 0, NULL, 0, NULL, NULL)
            """
        )

        # condition_occurrence (paludisme B50.9 + accouchement O80 chez femme uniquement)
        con.execute(
            """
            INSERT INTO cdm54.condition_occurrence VALUES
            (1, 1, 435308, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:10:00', NULL, NULL, 32827, 0, NULL, NULL, 1, NULL, 'B50.9', 0, NULL),
            (2, 2, 4066440, DATE '2025-03-01', TIMESTAMP '2025-03-01 10:00:00', NULL, NULL, 32827, 0, NULL, NULL, 2, NULL, 'O80', 0, NULL)
            """
        )

        # Résolution dynamique des concepts depuis le vocabulaire réel
        cid_temp = vocab.resolve_code("LOINC", "8310-5").standard_concept_id
        cid_pas = vocab.resolve_code("LOINC", "8480-6").standard_concept_id
        cid_pad = vocab.resolve_code("LOINC", "8462-4").standard_concept_id
        cid_fr = vocab.resolve_code("LOINC", "9279-1").standard_concept_id
        cid_gly = vocab.resolve_code("LOINC", "1558-6").standard_concept_id
        cid_ag = vocab.resolve_code("LOINC", "11884-4").standard_concept_id
        cid_muac = vocab.resolve_code("LOINC", "56072-2").standard_concept_id
        cid_cta = vocab.resolve_code("ATC", "P01BF01").standard_concept_id
        cid_vaa = vocab.resolve_code("ATC", "J07BL01").standard_concept_id

        # measurement : température + bilan tensionnel PAS > PAD + glycémie + FR + AG + MUAC
        con.execute(
            f"""
            INSERT INTO cdm54.measurement VALUES
            (1, 1, {cid_temp}, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:05:00', '09:05:00', 32827, 0, 38.8, NULL, 586323, NULL, NULL, NULL, 1, NULL, '8310-5', 0, 'Cel', NULL, '38.8', NULL, NULL),
            (2, 1, {cid_pas}, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:05:00', '09:05:00', 32827, 0, 145.0, NULL, 8876, NULL, NULL, NULL, 1, NULL, '8480-6', 0, 'mm[Hg]', NULL, '145.0', NULL, NULL),
            (3, 1, {cid_pad}, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:05:00', '09:05:00', 32827, 0, 92.0, NULL, 8876, NULL, NULL, NULL, 1, NULL, '8462-4', 0, 'mm[Hg]', NULL, '92.0', NULL, NULL),
            (4, 1, {cid_fr}, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:05:00', '09:05:00', 32827, 0, 24.0, NULL, 8541, NULL, NULL, NULL, 1, NULL, '9279-1', 0, '{{breaths}}/min', NULL, '24.0', NULL, NULL),
            (5, 1, {cid_gly}, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:05:00', '09:05:00', 32827, 0, 1.15, NULL, 8636, NULL, NULL, NULL, 1, NULL, '1558-6', 0, 'g/L', NULL, '1.15', NULL, NULL),
            (6, 2, {cid_ag}, DATE '2025-03-01', TIMESTAMP '2025-03-01 08:30:00', '08:30:00', 32827, 0, 38.0, NULL, 8512, NULL, NULL, NULL, 2, NULL, '11884-4', 0, 'wk', NULL, '38.0', NULL, NULL),
            (7, 2, {cid_muac}, DATE '2025-03-01', TIMESTAMP '2025-03-01 08:30:00', '08:30:00', 32827, 0, 245.0, NULL, 8588, NULL, NULL, NULL, 2, NULL, '56072-2', 0, 'mm', NULL, '245.0', NULL, NULL)
            """
        )

        # drug_exposure (médicament + vaccination PEV dans observation_period)
        con.execute(
            f"""
            INSERT INTO cdm54.drug_exposure VALUES
            (1, 1, {cid_cta}, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:15:00', DATE '2025-02-04', TIMESTAMP '2025-02-04 09:15:00', DATE '2025-02-04', 32827, NULL, NULL, 1.0, 3, 'CTA', 0, NULL, NULL, 1, NULL, 'P01BF01', 0, NULL, NULL),
            (2, 2, {cid_vaa}, DATE '2025-07-20', TIMESTAMP '2025-07-20 10:00:00', DATE '2025-07-20', TIMESTAMP '2025-07-20 10:00:00', DATE '2025-07-20', 32827, NULL, NULL, 1.0, 1, 'Vaccination PEV: VAA', 0, 'LOT-1', NULL, NULL, NULL, 'VAA', 0, NULL, NULL)
            """
        )

        # procedure_occurrence (accouchement chez patiente 2 uniquement - INV-02 OK)
        con.execute(
            """
            INSERT INTO cdm54.procedure_occurrence VALUES
            (1, 2, 4066440, DATE '2025-03-02', TIMESTAMP '2025-03-02 11:00:00', DATE '2025-03-02', TIMESTAMP '2025-03-02 11:00:00', 32827, 0, 1, NULL, 2, NULL, 'O80', 0, NULL)
            """
        )
    finally:
        con.close()
    return db_path


def test_load_omop_dqd_config() -> None:
    """Vérifie le chargement déclaratif Pydantic v2 de config/omop_dqd_rules.yaml."""
    cfg = load_omop_dqd_config(DEFAULT_DQD_CONFIG_PATH)
    assert cfg.cdm_schema == "cdm54"
    assert cfg.results_schema == "results"
    assert len(cfg.plausibility_ranges) == 7
    assert len(cfg.justified_exceptions) == 6
    exc_ids = set(cfg.exception_map().keys())
    assert {
        "DQD-COMP-005",
        "DQD-COMP-009",
        "DQD-COMP-010",
        "DQD-COMP-011",
        "DQD-COMP-012",
        "DQD-PLAU-002",
    } <= exc_ids


def test_achilles_characterization_and_idempotence(tmp_path: Path) -> None:
    """Vérifie les 21 analyses Achilles, les distributions 1815 et l'idempotence."""
    db_path = _build_synthetic_omop_db(tmp_path / "omop_test.duckdb")
    cfg = load_omop_dqd_config(DEFAULT_DQD_CONFIG_PATH)

    con = duckdb.connect(str(db_path))
    try:
        rep1, res1, dist1 = run_achilles(con, cfg)
        rep2, res2, dist2 = run_achilles(con, cfg)

        assert rep1.analyses_executed == 21
        assert rep1.person_count == 2
        assert rep1.gender_distribution["Masculin (8507)"] == 1
        assert rep1.gender_distribution["Féminin (8532)"] == 1
        assert len(rep1.measurement_distributions) == 7

        # Idempotence stricte entre deux exécutions
        assert len(res1) == len(res2)
        assert len(dist1) == len(dist2)
        assert res1 == res2
        assert dist1 == dist2

        # Vérification des tables persistées dans le schéma results
        n_catalog = con.execute("SELECT COUNT(*) FROM results.achilles_analysis").fetchone()
        assert n_catalog is not None and int(n_catalog[0]) == 21
    finally:
        con.close()


def test_dqd_nominal_passes_with_justified_exceptions(tmp_path: Path) -> None:
    """Vérifie les 37 contrôles DQD Kahn sur une base propre (0 FAIL bloquant)."""
    db_path = _build_synthetic_omop_db(tmp_path / "omop_clean.duckdb")
    out_dir = tmp_path / "dqd_out"

    report = run_omop_dqd(
        duckdb_path=db_path,
        config_path=DEFAULT_DQD_CONFIG_PATH,
        output_dir=out_dir,
        engine="duckdb",
    )

    assert report.engine_used == "duckdb_kahn"
    assert report.total_checks == 37
    assert report.failed_blocking_checks == 0
    assert report.adjusted_pass_rate == 100.0
    # Sur cette base propre sans nourrissons 2025, 5 exceptions justifiées s'appliquent
    assert report.failed_justified_checks == 5
    assert report.passed_checks == 32

    # Vérification des 4 artefacts publiés
    assert report.report_md_path is not None and report.report_md_path.exists()
    assert report.report_json_path is not None and report.report_json_path.exists()
    assert (
        report.achilles_results_json_path is not None and report.achilles_results_json_path.exists()
    )
    assert report.achilles_dist_json_path is not None and report.achilles_dist_json_path.exists()

    payload = json.loads(report.report_json_path.read_text(encoding="utf-8"))
    assert payload["engineUsed"] == "duckdb_kahn"
    assert payload["Overview"]["countTotal"] == 37
    assert payload["Overview"]["countFailedBlocking"] == 0
    assert len(payload["justifiedExceptions"]) == 5

    md_text = report.report_md_path.read_text(encoding="utf-8")
    assert "duckdb_kahn" in md_text
    assert "FAIL_JUSTIFIED" in md_text
    assert "DQD-COMP-009" in md_text


def test_dqd_detects_real_anomalies_on_corrupted_db(tmp_path: Path) -> None:
    """Prouve que DQD détecte réellement les anomalies de conformité et plausibilité."""
    db_path = _build_synthetic_omop_db(tmp_path / "omop_corrupted.duckdb")

    con = duckdb.connect(str(db_path))
    try:
        # 1. Inversion de dates visit_end_date < visit_start_date -> DQD-CONF-010
        con.execute(
            "UPDATE cdm54.visit_occurrence SET visit_end_date = DATE '2025-01-01' WHERE visit_occurrence_id = 1"
        )
        # 2. Concept standard absent de vocab.concept -> DQD-CONF-008
        con.execute("DELETE FROM vocab.concept WHERE concept_id = 9202")
        # 3. Médicament hors observation_period -> DQD-PLAU-004
        con.execute(
            "UPDATE cdm54.drug_exposure SET drug_exposure_start_date = DATE '2025-11-01', drug_exposure_end_date = DATE '2025-11-01' WHERE drug_exposure_id = 2"
        )
        # 4. Température physiologiquement impossible (99.5 C) -> DQD-PLAU-005
        con.execute("UPDATE cdm54.measurement SET value_as_number = 99.5 WHERE measurement_id = 1")
        # 5. Inversion tensionnelle PAS (80) <= PAD (110) -> DQD-PLAU-012
        con.execute("UPDATE cdm54.measurement SET value_as_number = 80.0 WHERE measurement_id = 2")
        con.execute("UPDATE cdm54.measurement SET value_as_number = 110.0 WHERE measurement_id = 3")
        # 6. Acte obstétrical O82 chez patient masculin (INV-02) -> DQD-PLAU-013
        con.execute(
            """
            INSERT INTO cdm54.procedure_occurrence VALUES
            (2, 1, 4066440, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:30:00', DATE '2025-02-01', TIMESTAMP '2025-02-01 09:30:00', 32827, 0, 1, NULL, 1, NULL, 'O82', 0, NULL)
            """
        )
        # 7. Événement antérieur à year_of_birth -> DQD-PLAU-001
        con.execute(
            "UPDATE cdm54.condition_occurrence SET condition_start_date = DATE '1980-01-01' WHERE condition_occurrence_id = 1"
        )
    finally:
        con.close()

    report = run_omop_dqd(
        duckdb_path=db_path,
        config_path=DEFAULT_DQD_CONFIG_PATH,
        output_dir=tmp_path / "dqd_corrupt_out",
        engine="duckdb",
    )

    by_id = {c.check_id: c for c in report.checks}
    for expected_fail_id in (
        "DQD-CONF-008",
        "DQD-CONF-010",
        "DQD-PLAU-001",
        "DQD-PLAU-004",
        "DQD-PLAU-005",
        "DQD-PLAU-012",
        "DQD-PLAU-013",
    ):
        assert by_id[expected_fail_id].status == "FAIL", (
            f"Le contrôle {expected_fail_id} aurait dû échouer (statut={by_id[expected_fail_id].status})"
        )
    assert report.failed_blocking_checks >= 7


def test_dqd_detects_orphan_foreign_key(tmp_path: Path) -> None:
    """Prouve que DQD-CONF-001 détecte une clé étrangère orpheline dans visit_occurrence."""
    db_path = _build_synthetic_omop_db(tmp_path / "omop_orphan_fk.duckdb")
    con = duckdb.connect(str(db_path))
    try:
        # Recrée visit_occurrence sans contrainte FK physique pour injecter un orphelin
        con.execute("CREATE TEMP TABLE tmp_visits AS SELECT * FROM cdm54.visit_occurrence")
        con.execute("DROP TABLE cdm54.procedure_occurrence")
        con.execute("DROP TABLE cdm54.drug_exposure")
        con.execute("DROP TABLE cdm54.observation")
        con.execute("DROP TABLE cdm54.measurement")
        con.execute("DROP TABLE cdm54.condition_occurrence")
        con.execute("DROP TABLE cdm54.visit_occurrence")
        con.execute("CREATE TABLE cdm54.visit_occurrence AS SELECT * FROM tmp_visits")
        con.execute(
            """
            INSERT INTO cdm54.visit_occurrence VALUES
            (999, 99999, 9202, DATE '2025-02-01', TIMESTAMP '2025-02-01 09:00:00',
             DATE '2025-02-01', TIMESTAMP '2025-02-01 10:00:00', 32827, NULL, 1,
             'AMB', 0, 0, NULL, 0, NULL, NULL)
            """
        )
        # Recrée les tables dépendantes vides pour permettre l'exécution des requêtes DQD
        con.execute(
            """
            CREATE TABLE cdm54.condition_occurrence (
                condition_occurrence_id INTEGER, person_id INTEGER, condition_concept_id INTEGER,
                condition_start_date DATE, condition_start_datetime TIMESTAMP,
                condition_end_date DATE, condition_end_datetime TIMESTAMP,
                condition_type_concept_id INTEGER, condition_status_concept_id INTEGER,
                stop_reason VARCHAR, provider_id INTEGER, visit_occurrence_id INTEGER,
                visit_detail_id INTEGER, condition_source_value VARCHAR,
                condition_source_concept_id INTEGER, condition_status_source_value VARCHAR
            );
            CREATE TABLE cdm54.measurement (
                measurement_id INTEGER, person_id INTEGER, measurement_concept_id INTEGER,
                measurement_date DATE, measurement_datetime TIMESTAMP, measurement_time VARCHAR,
                measurement_type_concept_id INTEGER, operator_concept_id INTEGER,
                value_as_number DOUBLE, value_as_concept_id INTEGER, unit_concept_id INTEGER,
                range_low DOUBLE, range_high DOUBLE, provider_id INTEGER,
                visit_occurrence_id INTEGER, visit_detail_id INTEGER,
                measurement_source_value VARCHAR, measurement_source_concept_id INTEGER,
                unit_source_value VARCHAR, unit_source_concept_id INTEGER,
                value_source_value VARCHAR, measurement_event_id INTEGER,
                meas_event_field_concept_id INTEGER
            );
            CREATE TABLE cdm54.observation (
                observation_id INTEGER, person_id INTEGER, observation_concept_id INTEGER,
                observation_date DATE, observation_datetime TIMESTAMP,
                observation_type_concept_id INTEGER, value_as_number DOUBLE,
                value_as_string VARCHAR, value_as_concept_id INTEGER,
                qualifier_concept_id INTEGER, unit_concept_id INTEGER, provider_id INTEGER,
                visit_occurrence_id INTEGER, visit_detail_id INTEGER,
                observation_source_value VARCHAR, observation_source_concept_id INTEGER,
                unit_source_value VARCHAR, qualifier_source_value VARCHAR,
                value_source_value VARCHAR, observation_event_id INTEGER,
                obs_event_field_concept_id INTEGER
            );
            CREATE TABLE cdm54.drug_exposure (
                drug_exposure_id INTEGER, person_id INTEGER, drug_concept_id INTEGER,
                drug_exposure_start_date DATE, drug_exposure_start_datetime TIMESTAMP,
                drug_exposure_end_date DATE, drug_exposure_end_datetime TIMESTAMP,
                verbatim_end_date DATE, drug_type_concept_id INTEGER, stop_reason VARCHAR,
                refills INTEGER, quantity DOUBLE, days_supply INTEGER, sig VARCHAR,
                route_concept_id INTEGER, lot_number VARCHAR, provider_id INTEGER,
                visit_occurrence_id INTEGER, visit_detail_id INTEGER,
                drug_source_value VARCHAR, drug_source_concept_id INTEGER,
                route_source_value VARCHAR, dose_unit_source_value VARCHAR
            );
            CREATE TABLE cdm54.procedure_occurrence (
                procedure_occurrence_id INTEGER, person_id INTEGER, procedure_concept_id INTEGER,
                procedure_date DATE, procedure_datetime TIMESTAMP, procedure_end_date DATE,
                procedure_end_datetime TIMESTAMP, procedure_type_concept_id INTEGER,
                modifier_concept_id INTEGER, quantity INTEGER, provider_id INTEGER,
                visit_occurrence_id INTEGER, visit_detail_id INTEGER,
                procedure_source_value VARCHAR, procedure_source_concept_id INTEGER,
                modifier_source_value VARCHAR
            );
            """
        )
    finally:
        con.close()

    report = run_omop_dqd(
        duckdb_path=db_path,
        config_path=DEFAULT_DQD_CONFIG_PATH,
        output_dir=tmp_path / "dqd_orphan_out",
        engine="duckdb",
    )
    by_id = {c.check_id: c for c in report.checks}
    assert by_id["DQD-CONF-001"].status == "FAIL"
    assert by_id["DQD-CONF-001"].num_violated_rows >= 1


def test_dqd_justified_exception_is_declarative(tmp_path: Path) -> None:
    """Retirer une exception de la configuration YAML fait repasser le contrôle en FAIL bloquant."""
    db_path = _build_synthetic_omop_db(tmp_path / "omop_exc.duckdb")
    raw_cfg = yaml.safe_load(DEFAULT_DQD_CONFIG_PATH.read_text(encoding="utf-8"))
    raw_cfg["justified_exceptions"] = [
        e for e in raw_cfg["justified_exceptions"] if e["check_id"] != "DQD-COMP-009"
    ]
    custom_cfg = tmp_path / "custom_dqd.yaml"
    custom_cfg.write_text(yaml.safe_dump(raw_cfg, sort_keys=False), encoding="utf-8")

    report = run_omop_dqd(
        duckdb_path=db_path,
        config_path=custom_cfg,
        output_dir=tmp_path / "dqd_exc_out",
        engine="duckdb",
    )
    by_id = {c.check_id: c for c in report.checks}
    assert by_id["DQD-COMP-009"].status == "FAIL"
    assert report.failed_blocking_checks == 1


def test_cli_omop_dqd_dry_run_strict_and_ohdsi_r(tmp_path: Path) -> None:
    """Teste les options CLI --dry-run, --strict et --engine ohdsi_r."""
    db_path = _build_synthetic_omop_db(tmp_path / "omop_cli.duckdb")
    out_dir = tmp_path / "cli_out"

    # 1. --dry-run
    res_dry = runner.invoke(
        app,
        ["omop", "dqd", "--duckdb-path", str(db_path), "--output-dir", str(out_dir), "--dry-run"],
    )
    assert res_dry.exit_code == 0, res_dry.output
    assert not (out_dir / "dqd_report.md").exists()

    # 2. --strict sur base propre -> exit 0
    res_ok = runner.invoke(
        app,
        ["omop", "dqd", "--duckdb-path", str(db_path), "--output-dir", str(out_dir), "--strict"],
    )
    assert res_ok.exit_code == 0, res_ok.output
    assert (out_dir / "dqd_report.md").exists()

    # 3. --strict sur base corrompue -> exit 1
    con = duckdb.connect(str(db_path))
    try:
        con.execute("UPDATE cdm54.measurement SET value_as_number = 120.0 WHERE measurement_id = 1")
    finally:
        con.close()
    res_fail = runner.invoke(
        app,
        ["omop", "dqd", "--duckdb-path", str(db_path), "--output-dir", str(out_dir), "--strict"],
    )
    assert res_fail.exit_code == 1, res_fail.output

    # 4. --engine ohdsi_r sans R/Docker OHDSI -> échec explicite et honnête
    res_r = runner.invoke(
        app,
        [
            "omop",
            "dqd",
            "--duckdb-path",
            str(db_path),
            "--output-dir",
            str(out_dir),
            "--engine",
            "ohdsi_r",
        ],
    )
    assert res_r.exit_code == 1


def test_real_omop_warehouse_dqd_strict_e2e(tmp_path: Path) -> None:
    """Valide l'entrepôt OMOP CDM 5.4 réel (1 000 patients) après correctifs ETL Étape 16."""
    if not DEFAULT_OMOP_DUCKDB_PATH.exists():
        if os.environ.get("STRICT_E2E") == "1":
            pytest.fail(
                f"Base OMOP réelle introuvable en mode STRICT_E2E=1 : {DEFAULT_OMOP_DUCKDB_PATH}"
            )
        pytest.skip("Base OMOP réelle absente localement.")

    report = run_omop_dqd(
        duckdb_path=DEFAULT_OMOP_DUCKDB_PATH,
        config_path=DEFAULT_DQD_CONFIG_PATH,
        output_dir=tmp_path / "real_dqd",
        engine="duckdb",
    )
    assert report.achilles is not None
    assert report.achilles.person_count == 1000
    assert report.total_checks == 37
    assert report.failed_blocking_checks == 0
    assert report.adjusted_pass_rate == 100.0
    assert report.failed_justified_checks == 6

    by_id = {c.check_id: c for c in report.checks}
    # Preuve que les 2 défauts ETL détectés à l'Étape 16 sont bien corrigés
    assert by_id["DQD-CONF-008"].status == "PASS"
    assert by_id["DQD-PLAU-004"].status == "PASS"
    assert by_id["DQD-PLAU-013"].status == "PASS"
