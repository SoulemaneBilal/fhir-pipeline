"""Audit d'intégrité référentielle SQL, pourcentage de concept 0 et rapports OMOP CDM 5.4."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.omop_etl.schemas import (
    DomainConceptMetrics,
    ForeignKeyCheckResult,
    OmopEtlSummary,
    ReferentialIntegrityReport,
)

if TYPE_CHECKING:
    import duckdb

REPORT_MD_FILENAME: str = "omop_etl_report.md"
REPORT_JSON_FILENAME: str = "omop_etl_report.json"

_FK_CHECKS: list[tuple[str, str, str, str, str]] = [
    (
        "care_site.location_id -> location",
        "cdm54.care_site",
        "location_id",
        "cdm54.location",
        "location_id",
    ),
    (
        "person.location_id -> location",
        "cdm54.person",
        "location_id",
        "cdm54.location",
        "location_id",
    ),
    (
        "person.care_site_id -> care_site",
        "cdm54.person",
        "care_site_id",
        "cdm54.care_site",
        "care_site_id",
    ),
    (
        "observation_period.person_id -> person",
        "cdm54.observation_period",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "visit_occurrence.person_id -> person",
        "cdm54.visit_occurrence",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "visit_occurrence.care_site_id -> care_site",
        "cdm54.visit_occurrence",
        "care_site_id",
        "cdm54.care_site",
        "care_site_id",
    ),
    (
        "condition_occurrence.person_id -> person",
        "cdm54.condition_occurrence",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "condition_occurrence.visit_occurrence_id -> visit_occurrence",
        "cdm54.condition_occurrence",
        "visit_occurrence_id",
        "cdm54.visit_occurrence",
        "visit_occurrence_id",
    ),
    (
        "measurement.person_id -> person",
        "cdm54.measurement",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "measurement.visit_occurrence_id -> visit_occurrence",
        "cdm54.measurement",
        "visit_occurrence_id",
        "cdm54.visit_occurrence",
        "visit_occurrence_id",
    ),
    (
        "observation.person_id -> person",
        "cdm54.observation",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "observation.visit_occurrence_id -> visit_occurrence",
        "cdm54.observation",
        "visit_occurrence_id",
        "cdm54.visit_occurrence",
        "visit_occurrence_id",
    ),
    (
        "drug_exposure.person_id -> person",
        "cdm54.drug_exposure",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "drug_exposure.visit_occurrence_id -> visit_occurrence",
        "cdm54.drug_exposure",
        "visit_occurrence_id",
        "cdm54.visit_occurrence",
        "visit_occurrence_id",
    ),
    (
        "procedure_occurrence.person_id -> person",
        "cdm54.procedure_occurrence",
        "person_id",
        "cdm54.person",
        "person_id",
    ),
    (
        "procedure_occurrence.visit_occurrence_id -> visit_occurrence",
        "cdm54.procedure_occurrence",
        "visit_occurrence_id",
        "cdm54.visit_occurrence",
        "visit_occurrence_id",
    ),
]

_DOMAIN_CONCEPT_SPECS: list[tuple[str, str, str, str]] = [
    ("Condition", "cdm54.condition_occurrence", "condition_concept_id", "condition_source_value"),
    ("Measurement", "cdm54.measurement", "measurement_concept_id", "measurement_source_value"),
    ("Observation", "cdm54.observation", "observation_concept_id", "observation_source_value"),
    ("Drug", "cdm54.drug_exposure", "drug_concept_id", "drug_source_value"),
    ("Procedure", "cdm54.procedure_occurrence", "procedure_concept_id", "procedure_source_value"),
]


def audit_referential_integrity(con: duckdb.DuckDBPyConnection) -> ReferentialIntegrityReport:
    """Vérifie par requêtes SQL toutes les clés étrangères cliniques OMOP CDM 5.4."""
    checks: list[ForeignKeyCheckResult] = []
    for name, child_tbl, fk_col, parent_tbl, pk_col in _FK_CHECKS:
        sql = f"""
            SELECT COUNT(*)
            FROM {child_tbl} c
            LEFT JOIN {parent_tbl} p ON c.{fk_col} = p.{pk_col}
            WHERE c.{fk_col} IS NOT NULL AND p.{pk_col} IS NULL
        """
        orphan_count = int(con.execute(sql).fetchone()[0])  # type: ignore[index]
        checks.append(
            ForeignKeyCheckResult(
                check_name=name,
                child_table=child_tbl,
                parent_table=parent_tbl,
                orphan_count=orphan_count,
            )
        )
    return ReferentialIntegrityReport(checks=checks)


def compute_concept_zero_metrics(
    con: duckdb.DuckDBPyConnection,
) -> tuple[list[DomainConceptMetrics], float]:
    """Calcule le pourcentage exact de `concept_id = 0` par domaine OMOP et au global."""
    metrics: list[DomainConceptMetrics] = []
    total_all = 0
    zero_all = 0

    for domain, table_name, cid_col, src_col in _DOMAIN_CONCEPT_SPECS:
        row = con.execute(
            f"""
            SELECT
                COUNT(*) AS total_rows,
                COALESCE(SUM(CASE WHEN {cid_col} > 0 THEN 1 ELSE 0 END), 0) AS mapped_rows,
                COALESCE(SUM(CASE WHEN {cid_col} = 0 OR {cid_col} IS NULL THEN 1 ELSE 0 END), 0) AS zero_rows
            FROM {table_name}
            """
        ).fetchone()
        assert row is not None
        total_rows, mapped_rows, zero_rows = int(row[0]), int(row[1]), int(row[2])

        unmapped_vals: list[str] = []
        if zero_rows > 0:
            unmapped_rows = con.execute(
                f"""
                SELECT DISTINCT COALESCE(CAST({src_col} AS VARCHAR), '<NULL>') AS sv
                FROM {table_name}
                WHERE {cid_col} = 0 OR {cid_col} IS NULL
                ORDER BY sv
                LIMIT 25
                """
            ).fetchall()
            unmapped_vals = [str(r[0]) for r in unmapped_rows]

        metrics.append(
            DomainConceptMetrics(
                domain=domain,
                table_name=table_name,
                total_rows=total_rows,
                mapped_rows=mapped_rows,
                concept_zero_rows=zero_rows,
                unmapped_source_values=unmapped_vals,
            )
        )
        total_all += total_rows
        zero_all += zero_rows

    overall_zero = round((zero_all / total_all) * 100.0, 2) if total_all > 0 else 0.0
    return metrics, overall_zero


def generate_omop_etl_reports(
    summary: OmopEtlSummary,
    report_dir: Path,
) -> tuple[Path, Path]:
    """Génère les rapports Markdown et JSON déterministes de l'ETL OMOP CDM 5.4."""
    r_dir = Path(report_dir)
    r_dir.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "table_counts": dict(sorted(summary.table_counts.items())),
        "expected_fhir_counts": dict(sorted(summary.expected_fhir_counts.items())),
        "counts_match": summary.counts_match,
        "dhis2_isolated_count": summary.dhis2_isolated_count,
        "dhis2_leaked_in_clinical": summary.dhis2_leaked_in_clinical,
        "referential_integrity": {
            "is_clean": summary.referential_integrity.is_clean,
            "total_orphans": summary.referential_integrity.total_orphans,
            "checks": [
                {
                    "check_name": c.check_name,
                    "orphan_count": c.orphan_count,
                    "passed": c.passed,
                }
                for c in summary.referential_integrity.checks
            ],
        },
        "overall_concept_zero_rate": summary.overall_concept_zero_rate,
        "concept_metrics_by_domain": [
            {
                "domain": m.domain,
                "table_name": m.table_name,
                "total_rows": m.total_rows,
                "mapped_rows": m.mapped_rows,
                "concept_zero_rows": m.concept_zero_rows,
                "mapped_rate": m.mapped_rate,
                "concept_zero_rate": m.concept_zero_rate,
                "unmapped_source_values": m.unmapped_source_values,
            }
            for m in summary.concept_metrics
        ],
    }

    json_path = r_dir / REPORT_JSON_FILENAME
    json_path.write_text(
        json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    lines: list[str] = [
        "# Rapport ETL FHIR R4 vers OMOP CDM 5.4 (Étape 15)",
        "",
        "## 1. Synthèse des Comptes OMOP CDM 5.4",
        "",
        f"- **Concordance comptes OMOP vs FHIR** : `{'CONFORME' if summary.counts_match else 'ECART'}`",
        f"- **Intégrité référentielle SQL (16 clés étrangères)** : "
        f"`{'CONFORME (0 orphelin)' if summary.referential_integrity.is_clean else f'{summary.referential_integrity.total_orphans} orphelin(s)'}`",
        f"- **Étanchéité agrégats DHIS2 (`INV-04`)** : `{summary.dhis2_isolated_count}` indicateurs isolés "
        f"dans `gold_dhis2_indicators.parquet`, `{summary.dhis2_leaked_in_clinical}` fuite(s) dans les tables cliniques OMOP",
        f"- **Taux global de `concept_id = 0`** : **{summary.overall_concept_zero_rate:.2f}%**",
        "",
        "| Table OMOP (`cdm54`) | Lignes Chargées |",
        "| :--- | ---: |",
    ]
    for tbl, cnt in sorted(summary.table_counts.items()):
        lines.append(f"| `{tbl}` | {cnt} |")

    lines.extend(
        [
            "",
            "## 2. Couverture Conceptuelle et Pourcentage de Concept 0 par Domaine",
            "",
            "| Domaine OMOP | Table | Total | Mappées (> 0) | Concept 0 | Taux Mappé (%) | % Concept 0 | Valeurs non appariées |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for m in summary.concept_metrics:
        unmapped_str = (
            ", ".join(m.unmapped_source_values[:10]) if m.unmapped_source_values else "Aucune"
        )
        lines.append(
            f"| **{m.domain}** | `{m.table_name}` | {m.total_rows} | {m.mapped_rows} | "
            f"{m.concept_zero_rows} | **{m.mapped_rate:.2f}%** | **{m.concept_zero_rate:.2f}%** | {unmapped_str} |"
        )

    lines.extend(
        [
            "",
            "## 3. Audit d'Intégrité Référentielle (Clés Étrangères)",
            "",
            "| Contrôle FK | Orphelins | Statut |",
            "| :--- | ---: | :---: |",
        ]
    )
    for chk in summary.referential_integrity.checks:
        status = "PASS" if chk.passed else "FAIL"
        lines.append(f"| `{chk.check_name}` | {chk.orphan_count} | {status} |")

    md_path = r_dir / REPORT_MD_FILENAME
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path, json_path
