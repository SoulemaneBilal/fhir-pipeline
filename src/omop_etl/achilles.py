"""Moteur de caractérisation descriptive Achilles pour OMOP CDM 5.4 (Étape 16).

🔒 **SOURCE DE VÉRITÉ** : Le conteneur R OHDSI officiel
(`docker/ohdsi/run_achilles_dqd.R`) constitue la source de vérité de référence pour la
caractérisation Achilles OMOP CDM 5.4 (voir `docs/architecture_source_of_truth.md`).
Cette implémentation Python en SQL DuckDB est un **fast check** destiné à la CI et à
l'exécution hors-ligne ; elle doit rester cohérente avec le moteur R OHDSI.

Implémente les 21 analyses OHDSI Achilles fondamentales en SQL directement sur
DuckDB, persiste les tables normalisées `results.achilles_analysis`,
`results.achilles_results` et `results.achilles_results_dist` de manière
idempotente et calcule les synthèses épidémiologiques togolaises.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.omop_etl.schemas import (
    AchillesAnalysisSummary,
    AchillesNumericDistribution,
    AchillesReport,
    OmopDqdConfig,
)

if TYPE_CHECKING:
    import duckdb

# Catalogue officiel des 21 analyses OHDSI Achilles implémentées
ACHILLES_ANALYSIS_CATALOG: list[tuple[int, str, str, str, str, str, str, str, bool]] = [
    (0, "Source name and CDM version", "Source", "source_name", "cdm_version", "", "", "", False),
    (1, "Number of persons", "Person", "", "", "", "", "", False),
    (2, "Number of persons by gender", "Person", "gender_concept_id", "", "", "", "", False),
    (3, "Number of persons by year of birth", "Person", "year_of_birth", "", "", "", "", False),
    (4, "Number of persons by race", "Person", "race_concept_id", "", "", "", "", False),
    (5, "Number of persons by ethnicity", "Person", "ethnicity_concept_id", "", "", "", "", False),
    (
        101,
        "Age at first observation period distribution",
        "Observation Period",
        "",
        "",
        "",
        "",
        "",
        True,
    ),
    (
        102,
        "Length of observation period (days) distribution",
        "Observation Period",
        "",
        "",
        "",
        "",
        "",
        True,
    ),
    (
        105,
        "Number of persons with observation period",
        "Observation Period",
        "",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        200,
        "Number of persons with at least one visit by visit_concept_id",
        "Visit",
        "visit_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        201,
        "Number of visit occurrence records by visit_concept_id",
        "Visit",
        "visit_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        202,
        "Number of visit occurrence records by start month (YYYYMM)",
        "Visit",
        "visit_year_month",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        400,
        "Number of persons with at least one condition by condition_concept_id",
        "Condition",
        "condition_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        401,
        "Number of condition occurrence records by condition_concept_id",
        "Condition",
        "condition_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        600,
        "Number of persons with at least one procedure by procedure_concept_id",
        "Procedure",
        "procedure_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        601,
        "Number of procedure occurrence records by procedure_concept_id",
        "Procedure",
        "procedure_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        700,
        "Number of persons with at least one drug exposure by drug_concept_id",
        "Drug",
        "drug_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        701,
        "Number of drug exposure records by drug_concept_id and drug_type_concept_id",
        "Drug",
        "drug_concept_id",
        "drug_type_concept_id",
        "",
        "",
        "",
        False,
    ),
    (
        1800,
        "Number of persons with at least one measurement by measurement_concept_id",
        "Measurement",
        "measurement_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        1801,
        "Number of measurement records by measurement_concept_id",
        "Measurement",
        "measurement_concept_id",
        "",
        "",
        "",
        "",
        False,
    ),
    (
        1815,
        "Distribution of numeric measurement values by measurement_concept_id and unit",
        "Measurement",
        "measurement_concept_id",
        "unit_source_value",
        "",
        "",
        "",
        True,
    ),
]

_GENDER_LABELS: dict[int, str] = {
    8507: "Masculin (8507)",
    8532: "Féminin (8532)",
}

_VISIT_LABELS: dict[int, str] = {
    9201: "Hospitalisation (9201)",
    9202: "Consultation ambulatoire (9202)",
    9203: "Urgences (9203)",
}


def _init_results_tables(con: duckdb.DuckDBPyConnection, results_schema: str) -> None:
    """Crée ou réinitialise les tables normalisées Achilles dans le schéma results."""
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {results_schema};")
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {results_schema}.achilles_analysis (
            analysis_id     INTEGER     NOT NULL,
            analysis_name   VARCHAR     NOT NULL,
            stratum_1_name  VARCHAR     NULL,
            stratum_2_name  VARCHAR     NULL,
            stratum_3_name  VARCHAR     NULL,
            stratum_4_name  VARCHAR     NULL,
            stratum_5_name  VARCHAR     NULL,
            is_default      INTEGER     NOT NULL,
            category        VARCHAR     NOT NULL
        );
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {results_schema}.achilles_results (
            analysis_id     INTEGER     NOT NULL,
            stratum_1       VARCHAR     NULL,
            stratum_2       VARCHAR     NULL,
            stratum_3       VARCHAR     NULL,
            stratum_4       VARCHAR     NULL,
            stratum_5       VARCHAR     NULL,
            count_value     BIGINT      NOT NULL
        );
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {results_schema}.achilles_results_dist (
            analysis_id     INTEGER     NOT NULL,
            stratum_1       VARCHAR     NULL,
            stratum_2       VARCHAR     NULL,
            stratum_3       VARCHAR     NULL,
            stratum_4       VARCHAR     NULL,
            stratum_5       VARCHAR     NULL,
            count_value     BIGINT      NOT NULL,
            min_value       DOUBLE      NULL,
            max_value       DOUBLE      NULL,
            avg_value       DOUBLE      NULL,
            stdev_value     DOUBLE      NULL,
            median_value    DOUBLE      NULL,
            p10_value       DOUBLE      NULL,
            p25_value       DOUBLE      NULL,
            p75_value       DOUBLE      NULL,
            p90_value       DOUBLE      NULL
        );
        """
    )
    con.executemany(
        f"""
        INSERT INTO {results_schema}.achilles_analysis
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (aid, name, s1, s2, s3, s4, s5, 1, cat)
            for aid, name, cat, s1, s2, s3, s4, s5, _ in ACHILLES_ANALYSIS_CATALOG
        ],
    )


def run_achilles(
    con: duckdb.DuckDBPyConnection,
    config: OmopDqdConfig,
    engine_used: str = "duckdb_kahn",
) -> tuple[AchillesReport, list[dict[str, Any]], list[dict[str, Any]]]:
    """Exécute les 21 analyses Achilles sur DuckDB et peuple le schéma results."""
    cdm = config.cdm_schema
    vocab = config.vocab_schema
    res = config.results_schema

    _init_results_tables(con, res)

    # 1. Analyses de comptage (achilles_results)
    count_queries: list[tuple[int, str]] = [
        (
            0,
            f"""
            SELECT 0, cdm_source_name, cdm_version, NULL, NULL, NULL, 1
            FROM {cdm}.cdm_source
            """,
        ),
        (
            1,
            f"""
            SELECT 1, NULL, NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.person
            """,
        ),
        (
            2,
            f"""
            SELECT 2, CAST(gender_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.person
            GROUP BY gender_concept_id
            ORDER BY gender_concept_id
            """,
        ),
        (
            3,
            f"""
            SELECT 3, CAST(year_of_birth AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.person
            GROUP BY year_of_birth
            ORDER BY year_of_birth
            """,
        ),
        (
            4,
            f"""
            SELECT 4, CAST(race_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.person
            GROUP BY race_concept_id
            ORDER BY race_concept_id
            """,
        ),
        (
            5,
            f"""
            SELECT 5, CAST(ethnicity_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.person
            GROUP BY ethnicity_concept_id
            ORDER BY ethnicity_concept_id
            """,
        ),
        (
            105,
            f"""
            SELECT 105, NULL, NULL, NULL, NULL, NULL, COUNT(DISTINCT person_id)
            FROM {cdm}.observation_period
            """,
        ),
        (
            200,
            f"""
            SELECT 200, CAST(visit_concept_id AS VARCHAR), NULL, NULL, NULL, NULL,
                   COUNT(DISTINCT person_id)
            FROM {cdm}.visit_occurrence
            GROUP BY visit_concept_id
            ORDER BY visit_concept_id
            """,
        ),
        (
            201,
            f"""
            SELECT 201, CAST(visit_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.visit_occurrence
            GROUP BY visit_concept_id
            ORDER BY visit_concept_id
            """,
        ),
        (
            202,
            f"""
            SELECT 202, STRFTIME(visit_start_date, '%Y%m'), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.visit_occurrence
            GROUP BY STRFTIME(visit_start_date, '%Y%m')
            ORDER BY 2
            """,
        ),
        (
            400,
            f"""
            SELECT 400, CAST(condition_concept_id AS VARCHAR), NULL, NULL, NULL, NULL,
                   COUNT(DISTINCT person_id)
            FROM {cdm}.condition_occurrence
            GROUP BY condition_concept_id
            ORDER BY condition_concept_id
            """,
        ),
        (
            401,
            f"""
            SELECT 401, CAST(condition_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.condition_occurrence
            GROUP BY condition_concept_id
            ORDER BY condition_concept_id
            """,
        ),
        (
            600,
            f"""
            SELECT 600, CAST(procedure_concept_id AS VARCHAR), NULL, NULL, NULL, NULL,
                   COUNT(DISTINCT person_id)
            FROM {cdm}.procedure_occurrence
            GROUP BY procedure_concept_id
            ORDER BY procedure_concept_id
            """,
        ),
        (
            601,
            f"""
            SELECT 601, CAST(procedure_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.procedure_occurrence
            GROUP BY procedure_concept_id
            ORDER BY procedure_concept_id
            """,
        ),
        (
            700,
            f"""
            SELECT 700, CAST(drug_concept_id AS VARCHAR), NULL, NULL, NULL, NULL,
                   COUNT(DISTINCT person_id)
            FROM {cdm}.drug_exposure
            GROUP BY drug_concept_id
            ORDER BY drug_concept_id
            """,
        ),
        (
            701,
            f"""
            SELECT 701, CAST(drug_concept_id AS VARCHAR), CAST(drug_type_concept_id AS VARCHAR),
                   NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.drug_exposure
            GROUP BY drug_concept_id, drug_type_concept_id
            ORDER BY drug_concept_id, drug_type_concept_id
            """,
        ),
        (
            1800,
            f"""
            SELECT 1800, CAST(measurement_concept_id AS VARCHAR), NULL, NULL, NULL, NULL,
                   COUNT(DISTINCT person_id)
            FROM {cdm}.measurement
            GROUP BY measurement_concept_id
            ORDER BY measurement_concept_id
            """,
        ),
        (
            1801,
            f"""
            SELECT 1801, CAST(measurement_concept_id AS VARCHAR), NULL, NULL, NULL, NULL, COUNT(*)
            FROM {cdm}.measurement
            GROUP BY measurement_concept_id
            ORDER BY measurement_concept_id
            """,
        ),
    ]

    for _, query in count_queries:
        con.execute(f"INSERT INTO {res}.achilles_results {query};")

    # 2. Analyses de distributions statistiques (achilles_results_dist)
    dist_queries: list[tuple[int, str]] = [
        (
            101,
            f"""
            WITH first_obs AS (
                SELECT
                    op.person_id,
                    CAST(EXTRACT(YEAR FROM MIN(op.observation_period_start_date)) - p.year_of_birth AS DOUBLE) AS val
                FROM {cdm}.observation_period op
                JOIN {cdm}.person p ON op.person_id = p.person_id
                GROUP BY op.person_id, p.year_of_birth
            )
            SELECT
                101, NULL, NULL, NULL, NULL, NULL,
                COUNT(*),
                MIN(val), MAX(val), ROUND(AVG(val), 4), ROUND(COALESCE(STDDEV_POP(val), 0.0), 4),
                ROUND(QUANTILE_CONT(val, 0.50), 4),
                ROUND(QUANTILE_CONT(val, 0.10), 4),
                ROUND(QUANTILE_CONT(val, 0.25), 4),
                ROUND(QUANTILE_CONT(val, 0.75), 4),
                ROUND(QUANTILE_CONT(val, 0.90), 4)
            FROM first_obs
            HAVING COUNT(*) > 0
            """,
        ),
        (
            102,
            f"""
            WITH durations AS (
                SELECT CAST(DATEDIFF('day', observation_period_start_date, observation_period_end_date) AS DOUBLE) AS val
                FROM {cdm}.observation_period
            )
            SELECT
                102, NULL, NULL, NULL, NULL, NULL,
                COUNT(*),
                MIN(val), MAX(val), ROUND(AVG(val), 4), ROUND(COALESCE(STDDEV_POP(val), 0.0), 4),
                ROUND(QUANTILE_CONT(val, 0.50), 4),
                ROUND(QUANTILE_CONT(val, 0.10), 4),
                ROUND(QUANTILE_CONT(val, 0.25), 4),
                ROUND(QUANTILE_CONT(val, 0.75), 4),
                ROUND(QUANTILE_CONT(val, 0.90), 4)
            FROM durations
            HAVING COUNT(*) > 0
            """,
        ),
        (
            1815,
            f"""
            SELECT
                1815,
                CAST(measurement_concept_id AS VARCHAR),
                COALESCE(unit_source_value, ''),
                NULL, NULL, NULL,
                COUNT(*),
                ROUND(MIN(CAST(value_as_number AS DOUBLE)), 4),
                ROUND(MAX(CAST(value_as_number AS DOUBLE)), 4),
                ROUND(AVG(CAST(value_as_number AS DOUBLE)), 4),
                ROUND(COALESCE(STDDEV_POP(CAST(value_as_number AS DOUBLE)), 0.0), 4),
                ROUND(QUANTILE_CONT(CAST(value_as_number AS DOUBLE), 0.50), 4),
                ROUND(QUANTILE_CONT(CAST(value_as_number AS DOUBLE), 0.10), 4),
                ROUND(QUANTILE_CONT(CAST(value_as_number AS DOUBLE), 0.25), 4),
                ROUND(QUANTILE_CONT(CAST(value_as_number AS DOUBLE), 0.75), 4),
                ROUND(QUANTILE_CONT(CAST(value_as_number AS DOUBLE), 0.90), 4)
            FROM {cdm}.measurement
            WHERE value_as_number IS NOT NULL
            GROUP BY measurement_concept_id, COALESCE(unit_source_value, '')
            ORDER BY measurement_concept_id, COALESCE(unit_source_value, '')
            """,
        ),
    ]

    for _, query in dist_queries:
        con.execute(f"INSERT INTO {res}.achilles_results_dist {query};")

    # 3. Extraction des résultats normalisés pour JSON et synthèses Markdown
    raw_results_rows = con.execute(
        f"""
        SELECT analysis_id, stratum_1, stratum_2, stratum_3, stratum_4, stratum_5, count_value
        FROM {res}.achilles_results
        ORDER BY analysis_id, stratum_1, stratum_2
        """
    ).fetchall()
    results_records: list[dict[str, Any]] = [
        {
            "analysis_id": int(r[0]),
            "stratum_1": r[1],
            "stratum_2": r[2],
            "stratum_3": r[3],
            "stratum_4": r[4],
            "stratum_5": r[5],
            "count_value": int(r[6]),
        }
        for r in raw_results_rows
    ]

    raw_dist_rows = con.execute(
        f"""
        SELECT analysis_id, stratum_1, stratum_2, stratum_3, stratum_4, stratum_5,
               count_value, min_value, max_value, avg_value, stdev_value,
               median_value, p10_value, p25_value, p75_value, p90_value
        FROM {res}.achilles_results_dist
        ORDER BY analysis_id, stratum_1, stratum_2
        """
    ).fetchall()
    dist_records: list[dict[str, Any]] = [
        {
            "analysis_id": int(r[0]),
            "stratum_1": r[1],
            "stratum_2": r[2],
            "stratum_3": r[3],
            "stratum_4": r[4],
            "stratum_5": r[5],
            "count_value": int(r[6]),
            "min_value": float(r[7]) if r[7] is not None else 0.0,
            "max_value": float(r[8]) if r[8] is not None else 0.0,
            "avg_value": float(r[9]) if r[9] is not None else 0.0,
            "stdev_value": float(r[10]) if r[10] is not None else 0.0,
            "median_value": float(r[11]) if r[11] is not None else 0.0,
            "p10_value": float(r[12]) if r[12] is not None else 0.0,
            "p25_value": float(r[13]) if r[13] is not None else 0.0,
            "p75_value": float(r[14]) if r[14] is not None else 0.0,
            "p90_value": float(r[15]) if r[15] is not None else 0.0,
        }
        for r in raw_dist_rows
    ]

    # Métadonnées source
    src_row = con.execute(
        f"SELECT cdm_source_name, cdm_version, EXTRACT(YEAR FROM cdm_release_date) FROM {cdm}.cdm_source LIMIT 1"
    ).fetchone()
    cdm_source_name = str(src_row[0]) if src_row else "Unknown CDM Source"
    cdm_version = str(src_row[1]) if src_row else config.cdm_version
    ref_year = int(src_row[2]) if (src_row and src_row[2] is not None) else 2025

    person_count_row = con.execute(f"SELECT COUNT(*) FROM {cdm}.person").fetchone()
    person_count = int(person_count_row[0]) if person_count_row else 0

    # Distribution par genre
    gender_rows = con.execute(
        f"SELECT gender_concept_id, COUNT(*) FROM {cdm}.person GROUP BY gender_concept_id ORDER BY gender_concept_id"
    ).fetchall()
    gender_distribution = {
        _GENDER_LABELS.get(int(cid), f"Concept {cid}"): int(cnt) for cid, cnt in gender_rows
    }

    # Pyramide des âges (référence : année de publication CDM)
    age_rows = con.execute(
        f"""
        WITH ages AS (
            SELECT ({ref_year} - year_of_birth) AS age
            FROM {cdm}.person
        )
        SELECT
            CASE
                WHEN age < 5 THEN '0-4 ans'
                WHEN age < 15 THEN '5-14 ans'
                WHEN age < 25 THEN '15-24 ans'
                WHEN age < 50 THEN '25-49 ans'
                WHEN age < 65 THEN '50-64 ans'
                ELSE '65+ ans'
            END AS tranche,
            CASE
                WHEN age < 5 THEN 1
                WHEN age < 15 THEN 2
                WHEN age < 25 THEN 3
                WHEN age < 50 THEN 4
                WHEN age < 65 THEN 5
                ELSE 6
            END AS ord,
            COUNT(*) AS cnt
        FROM ages
        GROUP BY tranche, ord
        ORDER BY ord
        """
    ).fetchall()
    age_pyramid = {str(r[0]): int(r[2]) for r in age_rows}

    # Types de séjours
    visit_rows = con.execute(
        f"SELECT visit_concept_id, COUNT(*) FROM {cdm}.visit_occurrence GROUP BY visit_concept_id ORDER BY visit_concept_id"
    ).fetchall()
    visit_type_distribution = {
        _VISIT_LABELS.get(int(cid), f"Concept {cid}"): int(cnt) for cid, cnt in visit_rows
    }

    # Top pathologies, médicaments/vaccins, actes
    top_conditions = [
        {
            "concept_id": int(r[0]),
            "concept_name": str(r[1]),
            "source_code": str(r[2]),
            "records": int(r[3]),
            "persons": int(r[4]),
        }
        for r in con.execute(
            f"""
            SELECT
                c.condition_concept_id,
                COALESCE(v.concept_name, c.condition_source_value, 'Non libellé') AS cname,
                MIN(COALESCE(c.condition_source_value, '')) AS src,
                COUNT(*) AS records,
                COUNT(DISTINCT c.person_id) AS persons
            FROM {cdm}.condition_occurrence c
            LEFT JOIN {vocab}.concept v ON c.condition_concept_id = v.concept_id
            GROUP BY c.condition_concept_id, COALESCE(v.concept_name, c.condition_source_value, 'Non libellé')
            ORDER BY records DESC, c.condition_concept_id ASC
            LIMIT 12
            """
        ).fetchall()
    ]

    top_drugs = [
        {
            "concept_id": int(r[0]),
            "concept_name": str(r[1]),
            "source_code": str(r[2]),
            "records": int(r[3]),
            "persons": int(r[4]),
        }
        for r in con.execute(
            f"""
            SELECT
                d.drug_concept_id,
                COALESCE(v.concept_name, d.drug_source_value, 'Non libellé') AS cname,
                MIN(COALESCE(d.drug_source_value, '')) AS src,
                COUNT(*) AS records,
                COUNT(DISTINCT d.person_id) AS persons
            FROM {cdm}.drug_exposure d
            LEFT JOIN {vocab}.concept v ON d.drug_concept_id = v.concept_id
            GROUP BY d.drug_concept_id, COALESCE(v.concept_name, d.drug_source_value, 'Non libellé')
            ORDER BY records DESC, d.drug_concept_id ASC
            LIMIT 12
            """
        ).fetchall()
    ]

    top_procedures = [
        {
            "concept_id": int(r[0]),
            "concept_name": str(r[1]),
            "source_code": str(r[2]),
            "records": int(r[3]),
            "persons": int(r[4]),
        }
        for r in con.execute(
            f"""
            SELECT
                p.procedure_concept_id,
                COALESCE(v.concept_name, p.procedure_source_value, 'Non libellé') AS cname,
                COALESCE(p.procedure_source_value, '') AS src,
                COUNT(*) AS records,
                COUNT(DISTINCT p.person_id) AS persons
            FROM {cdm}.procedure_occurrence p
            LEFT JOIN {vocab}.concept v ON p.procedure_concept_id = v.concept_id
            GROUP BY p.procedure_concept_id, COALESCE(v.concept_name, p.procedure_source_value, 'Non libellé'), COALESCE(p.procedure_source_value, '')
            ORDER BY records DESC, p.procedure_concept_id ASC
            LIMIT 10
            """
        ).fetchall()
    ]

    # Distributions numériques de mesures (1815) enrichies des libellés vocab
    meas_dist_rows = con.execute(
        f"""
        SELECT
            d.analysis_id,
            CAST(d.stratum_1 AS INTEGER) AS cid,
            COALESCE(v.concept_name, 'Concept ' || d.stratum_1) AS cname,
            COALESCE(d.stratum_2, '') AS unit_src,
            d.count_value,
            d.min_value, d.p10_value, d.p25_value, d.median_value,
            d.p75_value, d.p90_value, d.max_value, d.avg_value, d.stdev_value
        FROM {res}.achilles_results_dist d
        LEFT JOIN {vocab}.concept v ON CAST(d.stratum_1 AS INTEGER) = v.concept_id
        WHERE d.analysis_id = 1815
        ORDER BY d.count_value DESC, cid ASC
        """
    ).fetchall()
    measurement_distributions = [
        AchillesNumericDistribution(
            analysis_id=int(r[0]),
            concept_id=int(r[1]),
            concept_name=str(r[2]),
            unit_source_value=str(r[3]),
            count_value=int(r[4]),
            min_value=float(r[5]),
            p10_value=float(r[6]),
            p25_value=float(r[7]),
            median_value=float(r[8]),
            p75_value=float(r[9]),
            p90_value=float(r[10]),
            max_value=float(r[11]),
            avg_value=float(r[12]),
            stdev_value=float(r[13]),
        )
        for r in meas_dist_rows
    ]

    # Comptage de lignes par analysis_id
    counts_by_id: dict[int, int] = {}
    for rec in results_records:
        counts_by_id[rec["analysis_id"]] = counts_by_id.get(rec["analysis_id"], 0) + 1
    for rec in dist_records:
        counts_by_id[rec["analysis_id"]] = counts_by_id.get(rec["analysis_id"], 0) + 1

    analyses = [
        AchillesAnalysisSummary(
            analysis_id=aid,
            analysis_name=name,
            category=cat,
            row_count=counts_by_id.get(aid, 0),
            is_distribution=is_dist,
        )
        for aid, name, cat, _, _, _, _, _, is_dist in ACHILLES_ANALYSIS_CATALOG
    ]

    report = AchillesReport(
        engine_used=engine_used,
        cdm_source_name=cdm_source_name,
        cdm_version=cdm_version,
        person_count=person_count,
        analyses_executed=len(analyses),
        total_result_rows=len(results_records),
        total_dist_rows=len(dist_records),
        gender_distribution=gender_distribution,
        age_pyramid=age_pyramid,
        visit_type_distribution=visit_type_distribution,
        top_conditions=top_conditions,
        top_drugs=top_drugs,
        top_procedures=top_procedures,
        measurement_distributions=measurement_distributions,
        analyses=analyses,
    )
    return report, results_records, dist_records
