"""Moteur Data Quality Dashboard (cadre de Kahn) pour OMOP CDM 5.4 (Étape 16).

🔒 **SOURCE DE VÉRITÉ** : Le conteneur R OHDSI officiel
(`docker/ohdsi/run_achilles_dqd.R`, moteur `ohdsi_r`) constitue la source de vérité de
référence pour l'audit qualité OMOP CDM 5.4 (voir
`docs/architecture_source_of_truth.md`). Le moteur Python `duckdb_kahn` est un **fast check** destiné à la CI et à l'exécution hors-ligne ; il doit rester cohérent avec le
moteur R OHDSI.

Implémente 37 contrôles SQL répartis dans les 3 catégories du cadre de Kahn
(Conformance, Completeness, Plausibility) x 2 contextes (Verification, Validation),
applique le registre déclaratif des exceptions justifiées (`config/omop_dqd_rules.yaml`),
supporte l'invocation du conteneur R OHDSI officiel (`--engine ohdsi_r`) lorsqu'il
est disponible et publie des rapports JSON/Markdown transparents sur le moteur utilisé.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import yaml

from src.omop_etl.achilles import run_achilles
from src.omop_etl.audit import audit_referential_integrity
from src.omop_etl.schemas import (
    DqdCategorySummary,
    DqdCheckResult,
    DqdReport,
    JustifiedExceptionRule,
    OmopDqdConfig,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

DEFAULT_DQD_CONFIG_PATH: Path = Path("config/omop_dqd_rules.yaml")
DEFAULT_OMOP_DUCKDB_PATH: Path = Path("data/gold/omop/omop_cdm.duckdb")
DEFAULT_DQD_OUTPUT_DIR: Path = Path("docs/reports/omop_dqd")

DQD_REPORT_MD_FILENAME: str = "dqd_report.md"
DQD_REPORT_JSON_FILENAME: str = "dqd_results.json"
ACHILLES_RESULTS_JSON_FILENAME: str = "achilles_results.json"
ACHILLES_DIST_JSON_FILENAME: str = "achilles_results_dist.json"

_KAHN_CATEGORY_ORDER: tuple[str, ...] = ("Conformance", "Completeness", "Plausibility")


def load_omop_dqd_config(config_path: Path = DEFAULT_DQD_CONFIG_PATH) -> OmopDqdConfig:
    """Charge et valide la configuration déclarative DQD (Pydantic v2)."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Configuration DQD introuvable : {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return OmopDqdConfig.model_validate(raw)


def _pct(violated: int, denominator: int) -> float:
    """Calcule un pourcentage borné arrondi à 2 décimales."""
    if denominator <= 0:
        return 100.0 if violated > 0 else 0.0
    return round((violated / denominator) * 100.0, 2)


def _evaluate_check(
    *,
    check_id: str,
    check_name: str,
    category: str,
    subcategory: str,
    context: str,
    cdm_table: str,
    cdm_field: str,
    num_violated: int,
    num_denominator: int,
    threshold_pct: float,
    description: str,
    sql_query: str,
    exceptions: dict[str, JustifiedExceptionRule],
    fail_when_zero_denominator: bool = False,
) -> DqdCheckResult:
    """Évalue un contrôle DQD et applique le registre d'exceptions justifiées."""
    if fail_when_zero_denominator and num_denominator == 0:
        violated = max(num_violated, 1)
        pct_violated = 100.0
        failed = True
    else:
        violated = num_violated
        pct_violated = _pct(violated, num_denominator)
        failed = pct_violated > threshold_pct if threshold_pct > 0 else violated > 0

    if not failed:
        return DqdCheckResult(
            check_id=check_id,
            check_name=check_name,
            category=category,
            subcategory=subcategory,
            context=context,
            cdm_table=cdm_table,
            cdm_field=cdm_field,
            num_violated_rows=violated,
            num_denominator_rows=num_denominator,
            pct_violated_rows=pct_violated,
            threshold_pct=threshold_pct,
            status="PASS",
            description=description,
            sql_query=" ".join(sql_query.split()),
        )

    exc = exceptions.get(check_id)
    if exc is not None:
        return DqdCheckResult(
            check_id=check_id,
            check_name=check_name,
            category=category,
            subcategory=subcategory,
            context=context,
            cdm_table=cdm_table,
            cdm_field=cdm_field,
            num_violated_rows=violated,
            num_denominator_rows=num_denominator,
            pct_violated_rows=pct_violated,
            threshold_pct=threshold_pct,
            status="FAIL_JUSTIFIED",
            description=description,
            sql_query=" ".join(sql_query.split()),
            justification=exc.reason,
            reference=exc.reference,
            mitigation=exc.mitigation,
        )

    return DqdCheckResult(
        check_id=check_id,
        check_name=check_name,
        category=category,
        subcategory=subcategory,
        context=context,
        cdm_table=cdm_table,
        cdm_field=cdm_field,
        num_violated_rows=violated,
        num_denominator_rows=num_denominator,
        pct_violated_rows=pct_violated,
        threshold_pct=threshold_pct,
        status="FAIL",
        description=description,
        sql_query=" ".join(sql_query.split()),
    )


def _scalar_int(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    return int(row[0]) if (row is not None and row[0] is not None) else 0


def _scalar_pair(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[int, int]:
    row = con.execute(sql).fetchone()
    if row is None:
        return 0, 0
    return (
        int(row[0]) if row[0] is not None else 0,
        int(row[1]) if row[1] is not None else 0,
    )


def _sql_in_list(values: Sequence[str]) -> str:
    escaped = ["'" + v.replace("'", "''") + "'" for v in values]
    return ", ".join(escaped) if escaped else "''"


def execute_dqd_checks_duckdb(
    con: duckdb.DuckDBPyConnection,
    config: OmopDqdConfig,
) -> list[DqdCheckResult]:
    """Exécute les 37 contrôles DQD (cadre de Kahn) en SQL sur DuckDB."""
    cdm = config.cdm_schema
    vocab = config.vocab_schema
    exceptions = config.exception_map()
    checks: list[DqdCheckResult] = []

    # ------------------------------------------------------------------
    # 1. CONFORMANCE (12 contrôles : Relational, Value, Computational)
    # ------------------------------------------------------------------

    # DQD-CONF-001 : Intégrité référentielle complète sur les 16 clés étrangères
    fk_report = audit_referential_integrity(con)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-001",
            check_name="foreignKeyExists",
            category="Conformance",
            subcategory="Relational",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="foreign_keys (16 FK)",
            num_violated=fk_report.total_orphans,
            num_denominator=len(fk_report.checks),
            threshold_pct=0.0,
            description="Intégrité référentielle complète sur les 16 clés étrangères cliniques OMOP CDM 5.4.",
            sql_query="audit_referential_integrity(16 FK LEFT JOIN checks)",
            exceptions=exceptions,
        )
    )

    # DQD-CONF-002 : Unicité des clés primaires sur les 9 tables OMOP
    pk_specs = [
        ("person", "person_id"),
        ("observation_period", "observation_period_id"),
        ("visit_occurrence", "visit_occurrence_id"),
        ("condition_occurrence", "condition_occurrence_id"),
        ("measurement", "measurement_id"),
        ("drug_exposure", "drug_exposure_id"),
        ("procedure_occurrence", "procedure_occurrence_id"),
        ("care_site", "care_site_id"),
        ("location", "location_id"),
    ]
    pk_union = " UNION ALL ".join(
        f"SELECT COUNT(*) - COUNT(DISTINCT {pk}) AS dup, COUNT(*) AS tot FROM {cdm}.{tbl}"
        for tbl, pk in pk_specs
    )
    sql_pk = f"SELECT COALESCE(SUM(dup), 0), COALESCE(SUM(tot), 0) FROM ({pk_union})"
    v_pk, d_pk = _scalar_pair(con, sql_pk)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-002",
            check_name="isPrimaryKey",
            category="Conformance",
            subcategory="Relational",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="primary_keys (9 tables)",
            num_violated=v_pk,
            num_denominator=d_pk,
            threshold_pct=0.0,
            description="Unicité stricte des clés primaires sur toutes les tables OMOP CDM 5.4.",
            sql_query=sql_pk,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-003 : Conformité cdm_source (version 5.4)
    sql_cdm_src = f"""
        SELECT
            CASE WHEN COUNT(*) = 1 AND MAX(cdm_version) = '{config.cdm_version}'
                      AND MAX(cdm_version_concept_id) = 756265 THEN 0 ELSE 1 END AS viol,
            1 AS denom
        FROM {cdm}.cdm_source
    """
    v_src, d_src = _scalar_pair(con, sql_cdm_src)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-003",
            check_name="cdmSourceConformance",
            category="Conformance",
            subcategory="Value",
            context="Verification",
            cdm_table="cdm_source",
            cdm_field="cdm_version",
            num_violated=v_src,
            num_denominator=d_src,
            threshold_pct=0.0,
            description="Présence d'une métadonnée cdm_source conforme à OMOP CDM v5.4 (concept 756265).",
            sql_query=sql_cdm_src,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-004 : Champs obligatoires NOT NULL
    sql_req = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN person_id IS NULL OR gender_concept_id IS NULL OR year_of_birth IS NULL THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot FROM {cdm}.person
            UNION ALL
            SELECT SUM(CASE WHEN person_id IS NULL OR observation_period_start_date IS NULL OR observation_period_end_date IS NULL OR period_type_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.observation_period
            UNION ALL
            SELECT SUM(CASE WHEN person_id IS NULL OR visit_concept_id IS NULL OR visit_start_date IS NULL OR visit_end_date IS NULL OR visit_type_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.visit_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN person_id IS NULL OR condition_concept_id IS NULL OR condition_start_date IS NULL OR condition_type_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN person_id IS NULL OR measurement_concept_id IS NULL OR measurement_date IS NULL OR measurement_type_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.measurement
            UNION ALL
            SELECT SUM(CASE WHEN person_id IS NULL OR drug_concept_id IS NULL OR drug_exposure_start_date IS NULL OR drug_exposure_end_date IS NULL OR drug_type_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure
            UNION ALL
            SELECT SUM(CASE WHEN person_id IS NULL OR procedure_concept_id IS NULL OR procedure_date IS NULL OR procedure_type_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence
        )
    """
    v_req, d_req = _scalar_pair(con, sql_req)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-004",
            check_name="isRequired",
            category="Conformance",
            subcategory="Value",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="required_columns",
            num_violated=v_req,
            num_denominator=d_req,
            threshold_pct=0.0,
            description="Respect des colonnes obligatoires NOT NULL sur les 7 tables cliniques principales.",
            sql_query=sql_req,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-005 : Validité des gender_concept_id
    sql_gender = f"""
        SELECT
            COALESCE(SUM(CASE WHEN gender_concept_id NOT IN (8507, 8532) THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.person
    """
    v_g, d_g = _scalar_pair(con, sql_gender)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-005",
            check_name="isStandardValidGenderConcept",
            category="Conformance",
            subcategory="Value",
            context="Verification",
            cdm_table="person",
            cdm_field="gender_concept_id",
            num_violated=v_g,
            num_denominator=d_g,
            threshold_pct=0.0,
            description="Tous les patients portent un gender_concept_id standard OMOP (8507 ou 8532).",
            sql_query=sql_gender,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-006 : Validité des visit_concept_id
    sql_visit_c = f"""
        SELECT
            COALESCE(SUM(CASE WHEN visit_concept_id NOT IN (9201, 9202, 9203) THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.visit_occurrence
    """
    v_vc, d_vc = _scalar_pair(con, sql_visit_c)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-006",
            check_name="isStandardValidVisitConcept",
            category="Conformance",
            subcategory="Value",
            context="Verification",
            cdm_table="visit_occurrence",
            cdm_field="visit_concept_id",
            num_violated=v_vc,
            num_denominator=d_vc,
            threshold_pct=0.0,
            description="Tous les séjours portent un visit_concept_id standard (9201, 9202 ou 9203).",
            sql_query=sql_visit_c,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-007 : Validité des *_type_concept_id (EHR / Registry)
    sql_types = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN period_type_concept_id NOT IN (32817, 32827, 32828, 32838) THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot FROM {cdm}.observation_period
            UNION ALL
            SELECT SUM(CASE WHEN visit_type_concept_id NOT IN (32817, 32827, 32828, 32838) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.visit_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN condition_type_concept_id NOT IN (32817, 32827, 32828, 32838) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN measurement_type_concept_id NOT IN (32817, 32827, 32828, 32838) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.measurement
            UNION ALL
            SELECT SUM(CASE WHEN drug_type_concept_id NOT IN (32817, 32827, 32828, 32838) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure
            UNION ALL
            SELECT SUM(CASE WHEN procedure_type_concept_id NOT IN (32817, 32827, 32828, 32838) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence
        )
    """
    v_ty, d_ty = _scalar_pair(con, sql_types)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-007",
            check_name="isStandardValidTypeConcept",
            category="Conformance",
            subcategory="Value",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_type_concept_id",
            num_violated=v_ty,
            num_denominator=d_ty,
            threshold_pct=0.0,
            description="Tous les type_concept_id relèvent des concepts standards OMOP EHR (32817/32827/32828/32838).",
            sql_query=sql_types,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-008 : Tous les concepts standards (> 0) utilisés résolvent dans vocab.concept
    sql_vocab_ref = f"""
        WITH used_concepts AS (
            SELECT gender_concept_id AS cid FROM {cdm}.person WHERE gender_concept_id > 0
            UNION ALL SELECT period_type_concept_id FROM {cdm}.observation_period WHERE period_type_concept_id > 0
            UNION ALL SELECT visit_concept_id FROM {cdm}.visit_occurrence WHERE visit_concept_id > 0
            UNION ALL SELECT visit_type_concept_id FROM {cdm}.visit_occurrence WHERE visit_type_concept_id > 0
            UNION ALL SELECT condition_concept_id FROM {cdm}.condition_occurrence WHERE condition_concept_id > 0
            UNION ALL SELECT condition_type_concept_id FROM {cdm}.condition_occurrence WHERE condition_type_concept_id > 0
            UNION ALL SELECT measurement_concept_id FROM {cdm}.measurement WHERE measurement_concept_id > 0
            UNION ALL SELECT measurement_type_concept_id FROM {cdm}.measurement WHERE measurement_type_concept_id > 0
            UNION ALL SELECT unit_concept_id FROM {cdm}.measurement WHERE unit_concept_id IS NOT NULL AND unit_concept_id > 0
            UNION ALL SELECT value_as_concept_id FROM {cdm}.measurement WHERE value_as_concept_id IS NOT NULL AND value_as_concept_id > 0
            UNION ALL SELECT drug_concept_id FROM {cdm}.drug_exposure WHERE drug_concept_id > 0
            UNION ALL SELECT drug_type_concept_id FROM {cdm}.drug_exposure WHERE drug_type_concept_id > 0
            UNION ALL SELECT procedure_concept_id FROM {cdm}.procedure_occurrence WHERE procedure_concept_id > 0
            UNION ALL SELECT procedure_type_concept_id FROM {cdm}.procedure_occurrence WHERE procedure_type_concept_id > 0
        )
        SELECT
            COALESCE(SUM(CASE WHEN v.concept_id IS NULL THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM used_concepts u
        LEFT JOIN {vocab}.concept v ON u.cid = v.concept_id
    """
    v_vr, d_vr = _scalar_pair(con, sql_vocab_ref)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-008",
            check_name="conceptForeignKeyInVocab",
            category="Conformance",
            subcategory="Value",
            context="Validation",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_concept_id -> vocab.concept",
            num_violated=v_vr,
            num_denominator=d_vr,
            threshold_pct=0.0,
            description="100 % des concept_id (> 0) référencés dans les tables cliniques existent dans vocab.concept.",
            sql_query=sql_vocab_ref,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-009 : Étanchéité stricte INV-04 (zéro agrégat DHIS2 dans les tables cliniques)
    sql_inv04 = f"""
        SELECT COALESCE(SUM(leak), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN UPPER(COALESCE(observation_source_value, '')) LIKE '%DHIS2%' OR UPPER(COALESCE(observation_source_value, '')) LIKE '%MEASUREREPORT%' THEN 1 ELSE 0 END) AS leak, COUNT(*) AS tot FROM {cdm}.observation
            UNION ALL
            SELECT SUM(CASE WHEN UPPER(COALESCE(measurement_source_value, '')) LIKE '%DHIS2%' OR UPPER(COALESCE(measurement_source_value, '')) LIKE '%MEASUREREPORT%' THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.measurement
            UNION ALL
            SELECT SUM(CASE WHEN UPPER(COALESCE(condition_source_value, '')) LIKE '%DHIS2%' THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence
        )
    """
    v_inv04, d_inv04 = _scalar_pair(con, sql_inv04)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-009",
            check_name="dhis2AggregateIsolationInv04",
            category="Conformance",
            subcategory="Value",
            context="Validation",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_source_value",
            num_violated=v_inv04,
            num_denominator=max(d_inv04, 1),
            threshold_pct=0.0,
            description="Étanchéité stricte INV-04 : aucun agrégat DHIS2 (MeasureReport) dans les tables cliniques OMOP.",
            sql_query=sql_inv04,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-010 : Cohérence de l'ordre des dates (start_date <= end_date)
    sql_dates = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN observation_period_end_date < observation_period_start_date THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot FROM {cdm}.observation_period
            UNION ALL
            SELECT SUM(CASE WHEN visit_end_date < visit_start_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.visit_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN condition_end_date IS NOT NULL AND condition_end_date < condition_start_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN drug_exposure_end_date < drug_exposure_start_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure
            UNION ALL
            SELECT SUM(CASE WHEN procedure_end_date IS NOT NULL AND procedure_end_date < procedure_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence
        )
    """
    v_dt, d_dt = _scalar_pair(con, sql_dates)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-010",
            check_name="plausibleStartBeforeEnd",
            category="Conformance",
            subcategory="Computational",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="start_date <= end_date",
            num_violated=v_dt,
            num_denominator=d_dt,
            threshold_pct=0.0,
            description="Cohérence chronologique start_date <= end_date sur toutes les tables à intervalles.",
            sql_query=sql_dates,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-011 : Cohérence person.year_of_birth vs birth_datetime
    sql_yob = f"""
        SELECT
            COALESCE(SUM(CASE WHEN birth_datetime IS NOT NULL AND EXTRACT(YEAR FROM birth_datetime) != year_of_birth THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.person
    """
    v_yob, d_yob = _scalar_pair(con, sql_yob)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-011",
            check_name="yearOfBirthMatchesBirthDatetime",
            category="Conformance",
            subcategory="Computational",
            context="Verification",
            cdm_table="person",
            cdm_field="year_of_birth / birth_datetime",
            num_violated=v_yob,
            num_denominator=d_yob,
            threshold_pct=0.0,
            description="Cohérence exacte entre person.year_of_birth et l'année extraite de birth_datetime.",
            sql_query=sql_yob,
            exceptions=exceptions,
        )
    )

    # DQD-CONF-012 : Conformité drug_type_concept_id = 32827 sur les expositions cliniques et PEV
    sql_drug_type = f"""
        SELECT
            COALESCE(SUM(CASE WHEN drug_type_concept_id != 32827 THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.drug_exposure
    """
    v_drt, d_drt = _scalar_pair(con, sql_drug_type)
    checks.append(
        _evaluate_check(
            check_id="DQD-CONF-012",
            check_name="drugTypeConceptEhrEncounter",
            category="Conformance",
            subcategory="Computational",
            context="Verification",
            cdm_table="drug_exposure",
            cdm_field="drug_type_concept_id",
            num_violated=v_drt,
            num_denominator=d_drt,
            threshold_pct=0.0,
            description="Conformité Étape 15 : prescriptions et vaccinations PEV portent drug_type_concept_id = 32827.",
            sql_query=sql_drug_type,
            exceptions=exceptions,
        )
    )

    # ------------------------------------------------------------------
    # 2. COMPLETENESS (12 contrôles)
    # ------------------------------------------------------------------

    # DQD-COMP-001 : Tables démographiques et couverture 100 % observation_period
    sql_demo = f"""
        SELECT
            (SELECT COUNT(*) FROM {cdm}.person p LEFT JOIN {cdm}.observation_period op ON p.person_id = op.person_id WHERE op.person_id IS NULL)
            + CASE WHEN (SELECT COUNT(*) FROM {cdm}.care_site) = 0 THEN 1 ELSE 0 END
            + CASE WHEN (SELECT COUNT(*) FROM {cdm}.location) = 0 THEN 1 ELSE 0 END,
            (SELECT COUNT(*) FROM {cdm}.person)
    """
    v_demo, d_demo = _scalar_pair(con, sql_demo)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-001",
            check_name="personObservationPeriodCompleteness",
            category="Completeness",
            subcategory="Table",
            context="Verification",
            cdm_table="person / observation_period",
            cdm_field="person_id",
            num_violated=v_demo,
            num_denominator=d_demo,
            threshold_pct=0.0,
            description="100 % des patients disposent d'une période d'observation et care_site/location sont peuplées.",
            sql_query=sql_demo,
            exceptions=exceptions,
            fail_when_zero_denominator=True,
        )
    )

    # DQD-COMP-002 : Population visit_occurrence
    n_visits = _scalar_int(con, f"SELECT COUNT(*) FROM {cdm}.visit_occurrence")
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-002",
            check_name="measureVisitTableCompleteness",
            category="Completeness",
            subcategory="Table",
            context="Verification",
            cdm_table="visit_occurrence",
            cdm_field="*",
            num_violated=0 if n_visits > 0 else 1,
            num_denominator=max(n_visits, 1),
            threshold_pct=0.0,
            description="La table visit_occurrence est peuplée (> 0 séjour).",
            sql_query=f"SELECT COUNT(*) FROM {cdm}.visit_occurrence",
            exceptions=exceptions,
        )
    )

    # DQD-COMP-003 : Population condition_occurrence et measurement
    n_cond = _scalar_int(con, f"SELECT COUNT(*) FROM {cdm}.condition_occurrence")
    n_meas = _scalar_int(con, f"SELECT COUNT(*) FROM {cdm}.measurement")
    v_cm = (1 if n_cond == 0 else 0) + (1 if n_meas == 0 else 0)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-003",
            check_name="measureConditionAndMeasurementCompleteness",
            category="Completeness",
            subcategory="Table",
            context="Verification",
            cdm_table="condition_occurrence / measurement",
            cdm_field="*",
            num_violated=v_cm,
            num_denominator=2,
            threshold_pct=0.0,
            description="Les tables condition_occurrence et measurement sont toutes deux peuplées (> 0 ligne).",
            sql_query=f"SELECT COUNT(*) FROM {cdm}.condition_occurrence / {cdm}.measurement",
            exceptions=exceptions,
        )
    )

    # DQD-COMP-004 : Population drug_exposure et procedure_occurrence
    n_drug = _scalar_int(con, f"SELECT COUNT(*) FROM {cdm}.drug_exposure")
    n_proc = _scalar_int(con, f"SELECT COUNT(*) FROM {cdm}.procedure_occurrence")
    v_dp = (1 if n_drug == 0 else 0) + (1 if n_proc == 0 else 0)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-004",
            check_name="measureDrugAndProcedureCompleteness",
            category="Completeness",
            subcategory="Table",
            context="Verification",
            cdm_table="drug_exposure / procedure_occurrence",
            cdm_field="*",
            num_violated=v_dp,
            num_denominator=2,
            threshold_pct=0.0,
            description="Les tables drug_exposure et procedure_occurrence sont toutes deux peuplées (> 0 ligne).",
            sql_query=f"SELECT COUNT(*) FROM {cdm}.drug_exposure / {cdm}.procedure_occurrence",
            exceptions=exceptions,
        )
    )

    # DQD-COMP-005 : Population observation (attendue vide -> FAIL_JUSTIFIED)
    n_obs = _scalar_int(con, f"SELECT COUNT(*) FROM {cdm}.observation")
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-005",
            check_name="measureObservationTableCompleteness",
            category="Completeness",
            subcategory="Table",
            context="Verification",
            cdm_table="observation",
            cdm_field="*",
            num_violated=0 if n_obs > 0 else 1,
            num_denominator=1,
            threshold_pct=0.0,
            description="Vérification de population de la table cdm54.observation (> 0 ligne attendue en OHDSI générique).",
            sql_query=f"SELECT COUNT(*) FROM {cdm}.observation",
            exceptions=exceptions,
        )
    )

    # DQD-COMP-006 : Taux concept_id = 0 sur condition_occurrence et procedure_occurrence
    sql_c0_cp = f"""
        SELECT COALESCE(SUM(z), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN condition_concept_id = 0 OR condition_concept_id IS NULL THEN 1 ELSE 0 END) AS z, COUNT(*) AS tot FROM {cdm}.condition_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN procedure_concept_id = 0 OR procedure_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence
        )
    """
    v_c0cp, d_c0cp = _scalar_pair(con, sql_c0_cp)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-006",
            check_name="standardConceptRecordCompletenessConditionProcedure",
            category="Completeness",
            subcategory="Mapping",
            context="Validation",
            cdm_table="condition_occurrence / procedure_occurrence",
            cdm_field="condition_concept_id / procedure_concept_id",
            num_violated=v_c0cp,
            num_denominator=d_c0cp,
            threshold_pct=config.thresholds.max_concept_zero_pct,
            description=f"Taux de concept_id = 0 inférieur ou égal à {config.thresholds.max_concept_zero_pct:.1f}% sur Condition et Procedure.",
            sql_query=sql_c0_cp,
            exceptions=exceptions,
        )
    )

    # DQD-COMP-007 : Taux concept_id = 0 sur measurement et drug_exposure
    sql_c0_md = f"""
        SELECT COALESCE(SUM(z), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN measurement_concept_id = 0 OR measurement_concept_id IS NULL THEN 1 ELSE 0 END) AS z, COUNT(*) AS tot FROM {cdm}.measurement
            UNION ALL
            SELECT SUM(CASE WHEN drug_concept_id = 0 OR drug_concept_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure
        )
    """
    v_c0md, d_c0md = _scalar_pair(con, sql_c0_md)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-007",
            check_name="standardConceptRecordCompletenessMeasurementDrug",
            category="Completeness",
            subcategory="Mapping",
            context="Validation",
            cdm_table="measurement / drug_exposure",
            cdm_field="measurement_concept_id / drug_concept_id",
            num_violated=v_c0md,
            num_denominator=d_c0md,
            threshold_pct=config.thresholds.max_concept_zero_pct,
            description=f"Taux de concept_id = 0 inférieur ou égal à {config.thresholds.max_concept_zero_pct:.1f}% sur Measurement et Drug.",
            sql_query=sql_c0_md,
            exceptions=exceptions,
        )
    )

    # DQD-COMP-008 : Complétude unit_concept_id sur les mesures numériques
    sql_unit = f"""
        SELECT
            COALESCE(SUM(CASE WHEN unit_concept_id IS NULL OR unit_concept_id = 0 THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.measurement
        WHERE value_as_number IS NOT NULL
    """
    v_u, d_u = _scalar_pair(con, sql_unit)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-008",
            check_name="measureUnitCompleteness",
            category="Completeness",
            subcategory="Field",
            context="Verification",
            cdm_table="measurement",
            cdm_field="unit_concept_id",
            num_violated=v_u,
            num_denominator=d_u,
            threshold_pct=config.thresholds.max_concept_zero_pct,
            description=f"Taux de unit_concept_id = 0 sur les mesures numériques inférieur ou égal à {config.thresholds.max_concept_zero_pct:.1f}%.",
            sql_query=sql_unit,
            exceptions=exceptions,
        )
    )

    # DQD-COMP-009 : Complétude race_concept_id (FAIL_JUSTIFIED Loi 2019-014)
    sql_race = f"""
        SELECT
            COALESCE(SUM(CASE WHEN race_concept_id = 0 OR race_concept_id IS NULL THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.person
    """
    v_race, d_race = _scalar_pair(con, sql_race)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-009",
            check_name="measurePersonRaceCompleteness",
            category="Completeness",
            subcategory="Field",
            context="Verification",
            cdm_table="person",
            cdm_field="race_concept_id",
            num_violated=v_race,
            num_denominator=d_race,
            threshold_pct=5.0,
            description="Complétude de person.race_concept_id (> 0) selon le standard générique OHDSI.",
            sql_query=sql_race,
            exceptions=exceptions,
        )
    )

    # DQD-COMP-010 : Complétude ethnicity_concept_id (FAIL_JUSTIFIED Loi 2019-014)
    sql_eth = f"""
        SELECT
            COALESCE(SUM(CASE WHEN ethnicity_concept_id = 0 OR ethnicity_concept_id IS NULL THEN 1 ELSE 0 END), 0),
            COUNT(*)
        FROM {cdm}.person
    """
    v_eth, d_eth = _scalar_pair(con, sql_eth)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-010",
            check_name="measurePersonEthnicityCompleteness",
            category="Completeness",
            subcategory="Field",
            context="Verification",
            cdm_table="person",
            cdm_field="ethnicity_concept_id",
            num_violated=v_eth,
            num_denominator=d_eth,
            threshold_pct=5.0,
            description="Complétude de person.ethnicity_concept_id (> 0) selon le standard générique OHDSI.",
            sql_query=sql_eth,
            exceptions=exceptions,
        )
    )

    # DQD-COMP-011 : Complétude provider_id (FAIL_JUSTIFIED absence de Practitioner)
    sql_prov = f"""
        SELECT COALESCE(SUM(miss), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN provider_id IS NULL THEN 1 ELSE 0 END) AS miss, COUNT(*) AS tot FROM {cdm}.visit_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN provider_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence
            UNION ALL
            SELECT SUM(CASE WHEN provider_id IS NULL THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure
        )
    """
    v_prov, d_prov = _scalar_pair(con, sql_prov)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-011",
            check_name="measureProviderIdCompleteness",
            category="Completeness",
            subcategory="Field",
            context="Verification",
            cdm_table="visit / condition / drug",
            cdm_field="provider_id",
            num_violated=v_prov,
            num_denominator=d_prov,
            threshold_pct=5.0,
            description="Complétude de provider_id sur les tables cliniques principales.",
            sql_query=sql_prov,
            exceptions=exceptions,
        )
    )

    # DQD-COMP-012 : Exhaustivité du vocabulaire Athena (FAIL_JUSTIFIED ADR D-09)
    n_vocab = _scalar_int(con, f"SELECT COUNT(*) FROM {vocab}.concept")
    min_full = config.thresholds.min_vocab_full_concepts
    v_voc = 0 if n_vocab >= min_full else (min_full - n_vocab)
    checks.append(
        _evaluate_check(
            check_id="DQD-COMP-012",
            check_name="athenaVocabularyFullCoverage",
            category="Completeness",
            subcategory="Vocabulary",
            context="Validation",
            cdm_table="vocab.concept",
            cdm_field="concept_id",
            num_violated=v_voc,
            num_denominator=min_full,
            threshold_pct=0.0,
            description=f"Couverture du catalogue vocab.concept comparée au seuil Athena complet ({min_full} concepts).",
            sql_query=f"SELECT COUNT(*) FROM {vocab}.concept",
            exceptions=exceptions,
        )
    )

    # ------------------------------------------------------------------
    # 3. PLAUSIBILITY (13 contrôles : Temporal & Atemporal)
    # ------------------------------------------------------------------

    # DQD-PLAU-001 : Aucun événement clinique antérieur à l'année de naissance
    sql_before_yob = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN EXTRACT(YEAR FROM v.visit_start_date) < p.year_of_birth THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot FROM {cdm}.visit_occurrence v JOIN {cdm}.person p ON v.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN EXTRACT(YEAR FROM c.condition_start_date) < p.year_of_birth THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence c JOIN {cdm}.person p ON c.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN EXTRACT(YEAR FROM m.measurement_date) < p.year_of_birth THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.measurement m JOIN {cdm}.person p ON m.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN EXTRACT(YEAR FROM d.drug_exposure_start_date) < p.year_of_birth THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure d JOIN {cdm}.person p ON d.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN EXTRACT(YEAR FROM pr.procedure_date) < p.year_of_birth THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence pr JOIN {cdm}.person p ON pr.person_id = p.person_id
        )
    """
    v_byob, d_byob = _scalar_pair(con, sql_before_yob)
    checks.append(
        _evaluate_check(
            check_id="DQD-PLAU-001",
            check_name="plausibleAfterBirthYear",
            category="Plausibility",
            subcategory="Temporal",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_date >= person.year_of_birth",
            num_violated=v_byob,
            num_denominator=d_byob,
            threshold_pct=0.0,
            description="Aucun événement clinique antérieur à l'année de naissance du patient.",
            sql_query=sql_before_yob,
            exceptions=exceptions,
        )
    )

    # DQD-PLAU-002 : Événements antérieurs à la date exacte birth_datetime (FAIL_JUSTIFIED nourrissons 2025)
    sql_before_bdt = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN p.birth_datetime IS NOT NULL AND v.visit_start_date < CAST(p.birth_datetime AS DATE) THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot FROM {cdm}.visit_occurrence v JOIN {cdm}.person p ON v.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN p.birth_datetime IS NOT NULL AND c.condition_start_date < CAST(p.birth_datetime AS DATE) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence c JOIN {cdm}.person p ON c.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN p.birth_datetime IS NOT NULL AND m.measurement_date < CAST(p.birth_datetime AS DATE) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.measurement m JOIN {cdm}.person p ON m.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN p.birth_datetime IS NOT NULL AND d.drug_exposure_start_date < CAST(p.birth_datetime AS DATE) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure d JOIN {cdm}.person p ON d.person_id = p.person_id
            UNION ALL
            SELECT SUM(CASE WHEN p.birth_datetime IS NOT NULL AND pr.procedure_date < CAST(p.birth_datetime AS DATE) THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence pr JOIN {cdm}.person p ON pr.person_id = p.person_id
        )
    """
    v_bbdt, d_bbdt = _scalar_pair(con, sql_before_bdt)
    checks.append(
        _evaluate_check(
            check_id="DQD-PLAU-002",
            check_name="plausibleAfterExactBirthDate",
            category="Plausibility",
            subcategory="Temporal",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_date >= person.birth_datetime",
            num_violated=v_bbdt,
            num_denominator=d_bbdt,
            threshold_pct=0.0,
            description="Aucun événement clinique antérieur au jour exact person.birth_datetime.",
            sql_query=sql_before_bdt,
            exceptions=exceptions,
        )
    )

    # DQD-PLAU-003 : Aucun événement dans le futur (> cdm_release_date)
    sql_future = f"""
        WITH rel AS (SELECT MAX(cdm_release_date) AS rel_date FROM {cdm}.cdm_source)
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN v.visit_start_date > rel.rel_date OR v.visit_end_date > rel.rel_date THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot FROM {cdm}.visit_occurrence v CROSS JOIN rel
            UNION ALL
            SELECT SUM(CASE WHEN c.condition_start_date > rel.rel_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.condition_occurrence c CROSS JOIN rel
            UNION ALL
            SELECT SUM(CASE WHEN m.measurement_date > rel.rel_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.measurement m CROSS JOIN rel
            UNION ALL
            SELECT SUM(CASE WHEN d.drug_exposure_start_date > rel.rel_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.drug_exposure d CROSS JOIN rel
            UNION ALL
            SELECT SUM(CASE WHEN pr.procedure_date > rel.rel_date THEN 1 ELSE 0 END), COUNT(*) FROM {cdm}.procedure_occurrence pr CROSS JOIN rel
        )
    """
    v_fut, d_fut = _scalar_pair(con, sql_future)
    checks.append(
        _evaluate_check(
            check_id="DQD-PLAU-003",
            check_name="plausibleBeforeReleaseDate",
            category="Plausibility",
            subcategory="Temporal",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_date <= cdm_release_date",
            num_violated=v_fut,
            num_denominator=d_fut,
            threshold_pct=0.0,
            description="Aucun événement clinique postérieur à la date de publication cdm_source.cdm_release_date.",
            sql_query=sql_future,
            exceptions=exceptions,
        )
    )

    # DQD-PLAU-004 : 100 % des événements cliniques dans la fenêtre observation_period
    sql_in_obs = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN op.observation_period_id IS NULL THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot
            FROM {cdm}.visit_occurrence t
            LEFT JOIN {cdm}.observation_period op ON t.person_id = op.person_id AND t.visit_start_date BETWEEN op.observation_period_start_date AND op.observation_period_end_date
            UNION ALL
            SELECT SUM(CASE WHEN op.observation_period_id IS NULL THEN 1 ELSE 0 END), COUNT(*)
            FROM {cdm}.condition_occurrence t
            LEFT JOIN {cdm}.observation_period op ON t.person_id = op.person_id AND t.condition_start_date BETWEEN op.observation_period_start_date AND op.observation_period_end_date
            UNION ALL
            SELECT SUM(CASE WHEN op.observation_period_id IS NULL THEN 1 ELSE 0 END), COUNT(*)
            FROM {cdm}.measurement t
            LEFT JOIN {cdm}.observation_period op ON t.person_id = op.person_id AND t.measurement_date BETWEEN op.observation_period_start_date AND op.observation_period_end_date
            UNION ALL
            SELECT SUM(CASE WHEN op.observation_period_id IS NULL THEN 1 ELSE 0 END), COUNT(*)
            FROM {cdm}.drug_exposure t
            LEFT JOIN {cdm}.observation_period op ON t.person_id = op.person_id AND t.drug_exposure_start_date BETWEEN op.observation_period_start_date AND op.observation_period_end_date
            UNION ALL
            SELECT SUM(CASE WHEN op.observation_period_id IS NULL THEN 1 ELSE 0 END), COUNT(*)
            FROM {cdm}.procedure_occurrence t
            LEFT JOIN {cdm}.observation_period op ON t.person_id = op.person_id AND t.procedure_date BETWEEN op.observation_period_start_date AND op.observation_period_end_date
        )
    """
    v_obs, d_obs = _scalar_pair(con, sql_in_obs)
    checks.append(
        _evaluate_check(
            check_id="DQD-PLAU-004",
            check_name="measureEventsWithinObservationPeriod",
            category="Plausibility",
            subcategory="Temporal",
            context="Verification",
            cdm_table="ALL_CLINICAL",
            cdm_field="*_date BETWEEN observation_period",
            num_violated=v_obs,
            num_denominator=d_obs,
            threshold_pct=0.0,
            description="100 % des événements cliniques (séjours, diagnostics, mesures, médicaments/vaccins, actes) sont couverts par observation_period.",
            sql_query=sql_in_obs,
            exceptions=exceptions,
        )
    )

    # DQD-PLAU-005 .. DQD-PLAU-011 : Plausibilité physiologique des mesures numériques LOINC
    for rule in config.plausibility_ranges:
        loinc_esc = rule.loinc_code.replace("'", "''")
        sql_rng = f"""
            SELECT
                COALESCE(SUM(CASE WHEN value_as_number < {rule.min_value} OR value_as_number > {rule.max_value} THEN 1 ELSE 0 END), 0),
                COUNT(*)
            FROM {cdm}.measurement
            WHERE measurement_source_value = '{loinc_esc}'
              AND value_as_number IS NOT NULL
        """
        v_r, d_r = _scalar_pair(con, sql_rng)
        checks.append(
            _evaluate_check(
                check_id=rule.check_id,
                check_name=f"plausibleValueRange_{rule.loinc_code}",
                category="Plausibility",
                subcategory="Atemporal",
                context="Validation",
                cdm_table="measurement",
                cdm_field=f"value_as_number (LOINC {rule.loinc_code})",
                num_violated=v_r,
                num_denominator=d_r,
                threshold_pct=0.0,
                description=(
                    f"Plausibilité physiologique de {rule.label} "
                    f"(LOINC {rule.loinc_code}, {rule.unit_source_value}) dans [{rule.min_value}, {rule.max_value}]."
                ),
                sql_query=sql_rng,
                exceptions=exceptions,
            )
        )

    # DQD-PLAU-012 : Cohérence PAS > PAD et plausibilité de l'âge [0, max_age_years]
    max_age = config.thresholds.max_age_years
    sql_bp_age = f"""
        WITH rel AS (SELECT COALESCE(EXTRACT(YEAR FROM MAX(cdm_release_date)), 2025) AS yr FROM {cdm}.cdm_source),
             pas AS (SELECT visit_occurrence_id, value_as_number AS sbp FROM {cdm}.measurement WHERE measurement_source_value = '8480-6' AND value_as_number IS NOT NULL),
             pad AS (SELECT visit_occurrence_id, value_as_number AS dbp FROM {cdm}.measurement WHERE measurement_source_value = '8462-4' AND value_as_number IS NOT NULL)
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN pas.sbp <= pad.dbp THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot
            FROM pas JOIN pad ON pas.visit_occurrence_id = pad.visit_occurrence_id
            UNION ALL
            SELECT SUM(CASE WHEN (rel.yr - p.year_of_birth) < 0 OR (rel.yr - p.year_of_birth) > {max_age} THEN 1 ELSE 0 END), COUNT(*)
            FROM {cdm}.person p CROSS JOIN rel
        )
    """
    v_bpa, d_bpa = _scalar_pair(con, sql_bp_age)
    checks.append(
        _evaluate_check(
            check_id="DQD-PLAU-012",
            check_name="plausibleBloodPressureAndAge",
            category="Plausibility",
            subcategory="Atemporal",
            context="Validation",
            cdm_table="measurement / person",
            cdm_field="SBP > DBP & age in [0, 120]",
            num_violated=v_bpa,
            num_denominator=d_bpa,
            threshold_pct=0.0,
            description=f"Cohérence tensionnelle PAS > PAD sur bilans composites et âge patient dans [0, {max_age}] ans.",
            sql_query=sql_bp_age,
            exceptions=exceptions,
        )
    )

    # DQD-PLAU-013 : Cohérence clinique de genre INV-02 (0 acte/diagnostic obstétrical chez un homme)
    proc_codes_sql = _sql_in_list(config.female_only_procedure_source_codes)
    cond_codes_sql = _sql_in_list(config.female_only_condition_source_codes)
    sql_inv02 = f"""
        SELECT COALESCE(SUM(viol), 0), COALESCE(SUM(tot), 0) FROM (
            SELECT SUM(CASE WHEN p.gender_concept_id = 8507 THEN 1 ELSE 0 END) AS viol, COUNT(*) AS tot
            FROM {cdm}.procedure_occurrence pr
            JOIN {cdm}.person p ON pr.person_id = p.person_id
            WHERE pr.procedure_source_value IN ({proc_codes_sql})
            UNION ALL
            SELECT SUM(CASE WHEN p.gender_concept_id = 8507 THEN 1 ELSE 0 END), COUNT(*)
            FROM {cdm}.condition_occurrence c
            JOIN {cdm}.person p ON c.person_id = p.person_id
            WHERE c.condition_source_value IN ({cond_codes_sql})
        )
    """
    v_inv02, d_inv02 = _scalar_pair(con, sql_inv02)
    checks.append(
        _evaluate_check(
            check_id="DQD-PLAU-013",
            check_name="plausibleGenderObstetricInv02",
            category="Plausibility",
            subcategory="Atemporal",
            context="Validation",
            cdm_table="procedure_occurrence / condition_occurrence",
            cdm_field="gender_concept_id (INV-02)",
            num_violated=v_inv02,
            num_denominator=d_inv02,
            threshold_pct=0.0,
            description="Invariant clinique INV-02 : zéro acte ou diagnostic obstétrical/grossesse chez un patient masculin (8507).",
            sql_query=sql_inv02,
            exceptions=exceptions,
        )
    )

    return checks


def _summarize_by_category(checks: list[DqdCheckResult]) -> list[DqdCategorySummary]:
    """Agrège les taux de réussite DQD par catégorie du cadre de Kahn."""
    summaries: list[DqdCategorySummary] = []
    for cat in _KAHN_CATEGORY_ORDER:
        sub = [c for c in checks if c.category == cat]
        total = len(sub)
        passed = sum(1 for c in sub if c.status == "PASS")
        justified = sum(1 for c in sub if c.status == "FAIL_JUSTIFIED")
        blocking = sum(1 for c in sub if c.status == "FAIL")
        raw_rate = round((passed / total) * 100.0, 2) if total > 0 else 100.0
        adj_rate = round(((passed + justified) / total) * 100.0, 2) if total > 0 else 100.0
        summaries.append(
            DqdCategorySummary(
                category=cat,
                total=total,
                passed=passed,
                failed_justified=justified,
                failed_blocking=blocking,
                raw_pass_rate=raw_rate,
                adjusted_pass_rate=adj_rate,
            )
        )
    return summaries


def _write_dqd_outputs(
    report: DqdReport,
    achilles_results: list[dict[str, Any]],
    achilles_dist: list[dict[str, Any]],
    output_dir: Path,
) -> tuple[Path, Path, Path, Path]:
    """Écrit les 4 artefacts Achilles et DQD (JSON compatibles OHDSI + Markdown)."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    ach_res_path = out / ACHILLES_RESULTS_JSON_FILENAME
    ach_res_path.write_text(
        json.dumps(achilles_results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    ach_dist_path = out / ACHILLES_DIST_JSON_FILENAME
    ach_dist_path.write_text(
        json.dumps(achilles_dist, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    dqd_json_payload: dict[str, Any] = {
        "startTimestamp": report.generated_at,
        "executionTime": f"{report.execution_seconds:.3f} secs",
        "engineUsed": report.engine_used,
        "duckdbPath": str(report.duckdb_path) if report.duckdb_path else None,
        "Overview": {
            "countTotal": report.total_checks,
            "countPassed": report.passed_checks,
            "countFailedJustified": report.failed_justified_checks,
            "countFailedBlocking": report.failed_blocking_checks,
            "rawPassRatePct": report.raw_pass_rate,
            "adjustedPassRatePct": report.adjusted_pass_rate,
            "byCategory": [
                {
                    "category": s.category,
                    "total": s.total,
                    "passed": s.passed,
                    "failedJustified": s.failed_justified,
                    "failedBlocking": s.failed_blocking,
                    "rawPassRatePct": s.raw_pass_rate,
                    "adjustedPassRatePct": s.adjusted_pass_rate,
                }
                for s in report.by_category
            ],
        },
        "CheckResults": [
            {
                "checkId": c.check_id,
                "checkName": c.check_name,
                "category": c.category,
                "subcategory": c.subcategory,
                "context": c.context,
                "cdmTableName": c.cdm_table,
                "cdmFieldName": c.cdm_field,
                "numViolatedRows": c.num_violated_rows,
                "numDenominatorRows": c.num_denominator_rows,
                "pctViolatedRows": c.pct_violated_rows,
                "thresholdValue": c.threshold_pct,
                "status": c.status,
                "description": c.description,
                "queryText": c.sql_query,
                "justification": c.justification,
                "reference": c.reference,
                "mitigation": c.mitigation,
            }
            for c in report.checks
        ],
        "justifiedExceptions": [
            {
                "checkId": c.check_id,
                "checkName": c.check_name,
                "category": c.category,
                "cdmTableName": c.cdm_table,
                "cdmFieldName": c.cdm_field,
                "pctViolatedRows": c.pct_violated_rows,
                "reason": c.justification,
                "reference": c.reference,
                "mitigation": c.mitigation,
            }
            for c in report.checks
            if c.status == "FAIL_JUSTIFIED"
        ],
        "AchillesSummary": (
            {
                "cdmSourceName": report.achilles.cdm_source_name,
                "cdmVersion": report.achilles.cdm_version,
                "personCount": report.achilles.person_count,
                "analysesExecuted": report.achilles.analyses_executed,
                "totalResultRows": report.achilles.total_result_rows,
                "totalDistRows": report.achilles.total_dist_rows,
                "genderDistribution": report.achilles.gender_distribution,
                "agePyramid": report.achilles.age_pyramid,
                "visitTypeDistribution": report.achilles.visit_type_distribution,
                "topConditions": report.achilles.top_conditions,
                "topDrugs": report.achilles.top_drugs,
                "topProcedures": report.achilles.top_procedures,
            }
            if report.achilles is not None
            else None
        ),
    }

    json_path = out / DQD_REPORT_JSON_FILENAME
    json_path.write_text(
        json.dumps(dqd_json_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Rapport Markdown lisible en français
    lines: list[str] = [
        "# Rapport Qualité OMOP CDM 5.4 : Achilles & Data Quality Dashboard (Étape 16)",
        "",
        "## 1. Synthèse Exécutive",
        "",
        f"- **Moteur exécuté** : `{report.engine_used}` (transparent : exécution SQL DuckDB autonome ; conteneur officiel R OHDSI fourni dans `docker/ohdsi/` pour exécution PostgreSQL)",
        f"- **Entrepôt audité** : `{report.duckdb_path}`",
        f"- **Contrôles DQD exécutés (cadre de Kahn)** : **{report.total_checks}**",
        f"- **Contrôles réussis (`PASS`)** : **{report.passed_checks} / {report.total_checks}** (**{report.raw_pass_rate:.2f}%** brut)",
        f"- **Échecs contextuels justifiés (`FAIL_JUSTIFIED`)** : **{report.failed_justified_checks}** (documentés ci-dessous et dans `config/omop_dqd_rules.yaml`)",
        f"- **Échecs bloquants non justifiés (`FAIL`)** : **{report.failed_blocking_checks}**",
        f"- **Taux de réussite ajusté (conformes + exceptions documentées)** : **{report.adjusted_pass_rate:.2f}%**",
        "",
        "### Synthèse par Catégorie du Cadre de Kahn",
        "",
        "| Catégorie Kahn | Total | PASS | FAIL_JUSTIFIED | FAIL (Bloquant) | Taux Brut (%) | Taux Ajusté (%) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for s in report.by_category:
        lines.append(
            f"| **{s.category}** | {s.total} | {s.passed} | {s.failed_justified} | "
            f"{s.failed_blocking} | {s.raw_pass_rate:.2f}% | **{s.adjusted_pass_rate:.2f}%** |"
        )
    lines.append(
        f"| **TOTAL** | **{report.total_checks}** | **{report.passed_checks}** | "
        f"**{report.failed_justified_checks}** | **{report.failed_blocking_checks}** | "
        f"**{report.raw_pass_rate:.2f}%** | **{report.adjusted_pass_rate:.2f}%** |"
    )

    # Section 2 : Liste des échecs justifiés
    justified_checks = [c for c in report.checks if c.status == "FAIL_JUSTIFIED"]
    blocking_checks = [c for c in report.checks if c.status == "FAIL"]

    lines.extend(["", "## 2. Liste des Échecs Justifiés (`FAIL_JUSTIFIED`)", ""])
    if not justified_checks:
        lines.append("Aucun échec justifié enregistré lors de cette exécution.")
    else:
        lines.extend(
            [
                "| ID | Contrôle | Catégorie | Table / Champ | Violation (%) | Justification | Référence |",
                "| :--- | :--- | :--- | :--- | ---: | :--- | :--- |",
            ]
        )
        for c in justified_checks:
            lines.append(
                f"| `{c.check_id}` | `{c.check_name}` | {c.category} | `{c.cdm_table}` (`{c.cdm_field}`) | "
                f"{c.pct_violated_rows:.2f}% ({c.num_violated_rows}/{c.num_denominator_rows}) | "
                f"{c.justification or ''} | {c.reference or ''} |"
            )

    if blocking_checks:
        lines.extend(["", "## 2 bis. Échecs Bloquants Non Justifiés (`FAIL`)", ""])
        lines.extend(
            [
                "| ID | Contrôle | Catégorie | Table / Champ | Violations | Description |",
                "| :--- | :--- | :--- | :--- | ---: | :--- |",
            ]
        )
        for c in blocking_checks:
            lines.append(
                f"| `{c.check_id}` | `{c.check_name}` | {c.category} | `{c.cdm_table}` (`{c.cdm_field}`) | "
                f"{c.num_violated_rows}/{c.num_denominator_rows} ({c.pct_violated_rows:.2f}%) | {c.description} |"
            )

    # Section 3 : Caractérisation Achilles
    if report.achilles is not None:
        ach = report.achilles
        lines.extend(
            [
                "",
                "## 3. Caractérisation Descriptive Achilles",
                "",
                f"- **Source CDM** : `{ach.cdm_source_name}` (`{ach.cdm_version}`)",
                f"- **Population totale (`analysis_id = 1`)** : **{ach.person_count}** patients",
                f"- **Analyses Achilles exécutées** : **{ach.analyses_executed}** (`{ach.total_result_rows}` strates de comptage + `{ach.total_dist_rows}` distributions statistiques)",
                "",
                "### 3.1 Démographie et Types de Séjours",
                "",
                "| Stratification | Effectif |",
                "| :--- | ---: |",
            ]
        )
        for label, cnt in ach.gender_distribution.items():
            lines.append(f"| Genre : {label} | {cnt} |")
        for label, cnt in ach.visit_type_distribution.items():
            lines.append(f"| Séjour : {label} | {cnt} |")

        lines.extend(
            [
                "",
                "### 3.2 Pyramide des Âges",
                "",
                "| Tranche d'âge | Patients |",
                "| :--- | ---: |",
            ]
        )
        for tranche, cnt in ach.age_pyramid.items():
            lines.append(f"| {tranche} | {cnt} |")

        if ach.top_conditions:
            lines.extend(
                [
                    "",
                    "### 3.3 Pathologies Principales (`condition_occurrence`, analyses 400/401)",
                    "",
                    "| Concept ID | Libellé OMOP | Code Source | Occurrences | Patients |",
                    "| ---: | :--- | :--- | ---: | ---: |",
                ]
            )
            for item in ach.top_conditions:
                lines.append(
                    f"| `{item['concept_id']}` | {item['concept_name']} | `{item['source_code']}` | "
                    f"{item['records']} | {item['persons']} |"
                )

        if ach.measurement_distributions:
            lines.extend(
                [
                    "",
                    "### 3.4 Distributions Numériques des Mesures (`analysis_id = 1815`)",
                    "",
                    "| Concept ID | Mesure | Unité | N | Min | P25 | Médiane | P75 | Max | Moyenne |",
                    "| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
                ]
            )
            for md in ach.measurement_distributions:
                lines.append(
                    f"| `{md.concept_id}` | {md.concept_name} | `{md.unit_source_value}` | "
                    f"{md.count_value} | {md.min_value:.2f} | {md.p25_value:.2f} | "
                    f"{md.median_value:.2f} | {md.p75_value:.2f} | {md.max_value:.2f} | {md.avg_value:.2f} |"
                )

    # Section 4 : Détail intégral des 37 contrôles DQD
    lines.extend(
        [
            "",
            "## 4. Détail Intégral des Contrôles DQD (Cadre de Kahn)",
            "",
            "| ID | Catégorie | Sous-catégorie | Contexte | Contrôle | Table | Violations | Seuil (%) | Statut |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | ---: | ---: | :---: |",
        ]
    )
    for c in report.checks:
        lines.append(
            f"| `{c.check_id}` | {c.category} | {c.subcategory} | {c.context} | `{c.check_name}` | "
            f"`{c.cdm_table}` | {c.num_violated_rows}/{c.num_denominator_rows} ({c.pct_violated_rows:.2f}%) | "
            f"{c.threshold_pct:.1f}% | **{c.status}** |"
        )

    md_path = out / DQD_REPORT_MD_FILENAME
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return md_path, json_path, ach_res_path, ach_dist_path


def _run_ohdsi_r_engine(output_dir: Path) -> None:
    """Invoque le script R OHDSI officiel si Rscript ou l'image Docker est disponible."""
    r_script = Path("docker/ohdsi/run_achilles_dqd.R")
    rscript_bin = shutil.which("Rscript")
    if rscript_bin is not None and r_script.exists():
        proc = subprocess.run(
            [rscript_bin, str(r_script)],
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Échec de l'exécution Rscript OHDSI (code {proc.returncode}) : {proc.stderr.strip()}"
            )
        return

    docker_bin = shutil.which("docker")
    if docker_bin is not None:
        img_check = subprocess.run(
            [docker_bin, "image", "inspect", "fhir-ohdsi-dqd"],
            check=False,
            capture_output=True,
            text=True,
        )
        if img_check.returncode == 0:
            out_abs = str(Path(output_dir).resolve())
            proc = subprocess.run(
                [
                    docker_bin,
                    "run",
                    "--rm",
                    "--network",
                    "fhir-pipeline_net",
                    "-v",
                    f"{out_abs}:/output",
                    "fhir-ohdsi-dqd",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"Échec du conteneur Docker fhir-ohdsi-dqd (code {proc.returncode}) : {proc.stderr.strip()}"
                )
            return

    raise RuntimeError(
        "Moteur ohdsi_r indisponible : ni Rscript ni l'image Docker `fhir-ohdsi-dqd` "
        "n'est installé sur l'hôte. Construisez l'image avec "
        "`docker build -t fhir-ohdsi-dqd docker/ohdsi` ou utilisez `--engine duckdb` / `--engine auto`."
    )


def run_omop_dqd(
    duckdb_path: Path = DEFAULT_OMOP_DUCKDB_PATH,
    config_path: Path = DEFAULT_DQD_CONFIG_PATH,
    output_dir: Path = DEFAULT_DQD_OUTPUT_DIR,
    engine: str = "auto",
    dry_run: bool = False,
) -> DqdReport:
    """Exécute Achilles et le Data Quality Dashboard sur l'entrepôt OMOP CDM 5.4."""
    t0 = time.perf_counter()
    cfg = load_omop_dqd_config(config_path)

    engine_norm = engine.strip().lower()
    if engine_norm not in {"auto", "duckdb", "ohdsi_r"}:
        raise ValueError(f"Moteur DQD non supporté : {engine!r} (attendu: auto, duckdb, ohdsi_r)")

    if engine_norm == "ohdsi_r":
        if dry_run:
            raise RuntimeError(
                "Le mode --engine ohdsi_r requiert Rscript ou l'image Docker fhir-ohdsi-dqd."
            )
        _run_ohdsi_r_engine(output_dir)

    db_path = Path(duckdb_path)
    if not db_path.exists():
        raise FileNotFoundError(
            f"Base DuckDB OMOP introuvable : {db_path}. Exécutez d'abord `pipeline omop transform`."
        )

    engine_used = "duckdb_kahn"
    generated_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    if dry_run:
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            _scalar_int(con, f"SELECT COUNT(*) FROM {cfg.cdm_schema}.person")
        finally:
            con.close()
        return DqdReport(
            generated_at=generated_at,
            execution_seconds=round(time.perf_counter() - t0, 3),
            engine_used=engine_used,
            duckdb_path=db_path,
            total_checks=0,
            passed_checks=0,
            failed_justified_checks=0,
            failed_blocking_checks=0,
            raw_pass_rate=100.0,
            adjusted_pass_rate=100.0,
            dry_run=True,
        )

    con = duckdb.connect(str(db_path))
    try:
        achilles_report, achilles_results, achilles_dist = run_achilles(
            con,
            cfg,
            engine_used=engine_used,
        )
        checks = execute_dqd_checks_duckdb(con, cfg)
    finally:
        con.close()

    by_category = _summarize_by_category(checks)
    total = len(checks)
    passed = sum(1 for c in checks if c.status == "PASS")
    justified = sum(1 for c in checks if c.status == "FAIL_JUSTIFIED")
    blocking = sum(1 for c in checks if c.status == "FAIL")
    raw_rate = round((passed / total) * 100.0, 2) if total > 0 else 100.0
    adj_rate = round(((passed + justified) / total) * 100.0, 2) if total > 0 else 100.0

    report = DqdReport(
        generated_at=generated_at,
        execution_seconds=round(time.perf_counter() - t0, 3),
        engine_used=engine_used,
        duckdb_path=db_path,
        total_checks=total,
        passed_checks=passed,
        failed_justified_checks=justified,
        failed_blocking_checks=blocking,
        raw_pass_rate=raw_rate,
        adjusted_pass_rate=adj_rate,
        by_category=by_category,
        checks=checks,
        achilles=achilles_report,
    )

    md_path, json_path, ach_res_path, ach_dist_path = _write_dqd_outputs(
        report=report,
        achilles_results=achilles_results,
        achilles_dist=achilles_dist,
        output_dir=output_dir,
    )
    report.report_md_path = md_path
    report.report_json_path = json_path
    report.achilles_results_json_path = ach_res_path
    report.achilles_dist_json_path = ach_dist_path
    return report
