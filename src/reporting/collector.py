"""Collecteur dynamique des métriques du Rapport Avant / Après (Étape 18).

Agrège exclusivement les artefacts réels produits dans l'espace de travail
(aucune valeur codée en dur) sur les 5 piliers exigés par `technique.md` :
1. Qualité initiale vs finale (6 dimensions Bronze vs Silver + Gold FHIR / OMOP / IA)
2. Taux de récupération face à la vérité terrain
3. Rejets et mises en quarantaine par cause
4. Mapping terminologique et % concept 0 OMOP
5. Performance du rapprochement de patients MPI Splink
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from src.matching.config import DEFAULT_THRESHOLD_MATCH, DEFAULT_THRESHOLD_REVIEW
from src.matching.engine import run_linkage
from src.matching.evaluation import evaluate_linkage_against_ground_truth
from src.reporting.schemas import (
    BeforeAfterReport,
    CleaningRuleImpactRow,
    DimensionComparisonRow,
    DomainRecoveryRow,
    PatientMatchingSection,
    QualityComparisonSection,
    RecoverySection,
    RejectionCauseRow,
    RejectionsSection,
    TerminologyDomainRow,
    TerminologySection,
)

_DIMENSION_LABELS_FR: tuple[tuple[str, str], ...] = (
    ("completeness", "Complétude"),
    ("accuracy", "Exactitude"),
    ("consistency", "Cohérence"),
    ("uniqueness", "Unicité"),
    ("validity", "Validité"),
    ("timeliness", "Actualité"),
)


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Artefact JSON requis introuvable : {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _normalize_rejection_cause(error_code: str, raw_message: str) -> str:
    """Normalise un message d'erreur technique en cause racine lisible et agrégeable."""
    msg = raw_message.strip()
    if "value_quantity" in msg and "value_string" in msg:
        return "Observation dépourvue de valeur numérique et textuelle (sentinelle nettoyée en NaN)"
    if "gender" in msg.lower() or "inv-02" in msg.lower():
        return "Incohérence clinique de genre (invariant INV-02)"
    if "date" in msg.lower() or "ERR_DATE" in error_code:
        return "Date malformée ou chronologiquement invalide"
    if "reference" in msg.lower():
        return "Référence inter-ressources non résolue"
    first_line = msg.splitlines()[0] if msg else error_code
    return first_line[:120]


def _collect_quality_section(ws: Path) -> QualityComparisonSection:
    bronze = _load_json(ws / "docs/reports/profiling_bronze.json")
    silver = _load_json(ws / "docs/reports/profiling_silver.json")
    fhir_val = _load_json(ws / "docs/reports/fhir_validation_report.json")
    omop_etl = _load_json(ws / "docs/reports/omop_etl_report.json")
    omop_dqd = _load_json(ws / "docs/reports/omop_dqd/dqd_results.json")
    ai_manifest = _load_json(ws / "data/gold/ai/export_manifest.json")

    b_dims = bronze.get("dimensions", {})
    s_dims = silver.get("dimensions", {})
    dim_rows: list[DimensionComparisonRow] = []
    for key, label_fr in _DIMENSION_LABELS_FR:
        b_val = round(float(b_dims.get(key, 0.0)), 2)
        s_val = round(float(s_dims.get(key, 0.0)), 2)
        dim_rows.append(
            DimensionComparisonRow(
                dimension=key,
                label_fr=label_fr,
                bronze_score=b_val,
                silver_score=s_val,
                delta_pct=round(s_val - b_val, 2),
            )
        )

    recall_list = bronze.get("recall_metrics", [])
    tot_injected = sum(int(m.get("total_injected", 0)) for m in recall_list if isinstance(m, dict))
    tot_detected = sum(int(m.get("detected_count", 0)) for m in recall_list if isinstance(m, dict))
    recall_pct = round((tot_detected / tot_injected) * 100.0, 2) if tot_injected > 0 else 100.0

    # Journal d'audit du nettoyage Silver
    cleaning_log_path = ws / "data/silver/cleaning_audit_log.parquet"
    cleaning_rows: list[CleaningRuleImpactRow] = []
    total_cells_cleaned = 0
    if cleaning_log_path.exists():
        df_clean = pd.read_parquet(cleaning_log_path)
        total_cells_cleaned = len(df_clean)
        if not df_clean.empty and "rule_applied" in df_clean.columns:
            rule_col = "rule_applied"
            tbl_col = "table_name" if "table_name" in df_clean.columns else None
            for rule_id, grp in df_clean.groupby(rule_col):
                tables_list = (
                    sorted({str(t) for t in grp[tbl_col].dropna().unique()})
                    if tbl_col is not None
                    else []
                )
                cleaning_rows.append(
                    CleaningRuleImpactRow(
                        rule_id=str(rule_id),
                        modifications_count=len(grp),
                        affected_tables=tables_list,
                    )
                )
            cleaning_rows.sort(key=lambda r: (-r.modifications_count, r.rule_id))

    b_overall = round(float(bronze.get("overall_score", 0.0)), 2)
    s_overall = round(float(silver.get("overall_score", 0.0)), 2)
    b_issues = int(bronze.get("total_issues_detected", 0))
    s_issues = int(silver.get("total_issues_detected", 0))

    tot_fhir_scanned = int(fhir_val.get("total_resources_scanned", 0))
    valid_fhir = int(fhir_val.get("valid_resources_count", 0))
    fhir_valid_pct = (
        round((valid_fhir / tot_fhir_scanned) * 100.0, 2) if tot_fhir_scanned > 0 else 100.0
    )

    dqd_ov = omop_dqd.get("Overview", {})
    ai_tables = ai_manifest.get("tables", [])
    ai_priv = ai_manifest.get("privacy_audit", {})
    ai_leaks = (
        len(ai_priv.get("forbidden_column_hits", []))
        + len(ai_priv.get("forbidden_value_hits", []))
        + len(ai_priv.get("facility_name_hits", []))
    )

    return QualityComparisonSection(
        rows_analyzed_bronze=int(bronze.get("total_rows_analyzed", 0)),
        rows_analyzed_silver=int(silver.get("total_rows_analyzed", 0)),
        bronze_overall_score=b_overall,
        silver_overall_score=s_overall,
        delta_overall_pct=round(s_overall - b_overall, 2),
        bronze_issues_detected=b_issues,
        silver_issues_detected=s_issues,
        issues_resolved=max(0, b_issues - s_issues),
        alterations_injected=tot_injected,
        alterations_detected=tot_detected,
        alterations_recall_pct=recall_pct,
        total_cells_cleaned=total_cells_cleaned,
        dimensions=dim_rows,
        cleaning_by_rule=cleaning_rows,
        fhir_resources_validated=valid_fhir,
        fhir_valid_rate_pct=fhir_valid_pct,
        omop_fk_orphans=int(omop_etl.get("referential_integrity", {}).get("total_orphans", 0)),
        omop_dqd_total_checks=int(dqd_ov.get("countTotal", 0)),
        omop_dqd_passed_checks=int(dqd_ov.get("countPassed", 0)),
        omop_dqd_justified_checks=int(dqd_ov.get("countFailedJustified", 0)),
        omop_dqd_blocking_checks=int(dqd_ov.get("countFailedBlocking", 0)),
        omop_dqd_raw_pass_rate_pct=round(float(dqd_ov.get("rawPassRatePct", 0.0)), 2),
        omop_dqd_adjusted_pass_rate_pct=round(float(dqd_ov.get("adjustedPassRatePct", 0.0)), 2),
        ai_pandera_tables_total=len(ai_tables),
        ai_pandera_tables_passed=sum(1 for t in ai_tables if t.get("pandera_validated")),
        ai_direct_identifier_leaks=ai_leaks,
    )


def _collect_recovery_section(ws: Path) -> RecoverySection:
    fhir_val = _load_json(ws / "docs/reports/fhir_validation_report.json")
    raw_domains = fhir_val.get("recovery_by_domain", [])

    domain_rows: list[DomainRecoveryRow] = []
    truth_tot = 0
    rec_tot = 0
    quar_tot = 0

    for item in raw_domains:
        if not isinstance(item, dict):
            continue
        t_cnt = int(item.get("truth_count", 0))
        r_cnt = int(item.get("equivalent_truth_recovered", 0))
        q_up = int(item.get("quarantined_upstream_count", 0))
        q_val = int(item.get("quarantined_validation_count", 0))
        truth_tot += t_cnt
        rec_tot += r_cnt
        quar_tot += q_up + q_val
        domain_rows.append(
            DomainRecoveryRow(
                domain=str(item.get("domain", "")),
                truth_count=t_cnt,
                recovered_count=r_cnt,
                quarantined_upstream=q_up,
                quarantined_validation=q_val,
                recovery_rate_pct=round(float(item.get("recovery_rate", 0.0)), 2),
                accounted_rate_pct=round(float(item.get("accounted_rate", 0.0)), 2),
            )
        )

    dhis2_info = fhir_val.get("dhis2_indicators", {})
    dhis2_truth = int(dhis2_info.get("truth", dhis2_info.get("truth_count", 0)))
    dhis2_rec = int(
        dhis2_info.get(
            "validated",
            dhis2_info.get("validated_count", dhis2_info.get("recovered_count", dhis2_truth)),
        )
    )
    dhis2_rate = round((dhis2_rec / dhis2_truth) * 100.0, 2) if dhis2_truth > 0 else 100.0

    return RecoverySection(
        clinical_truth_total=truth_tot,
        clinical_recovered_total=rec_tot,
        clinical_quarantined_total=quar_tot,
        overall_recovery_rate_pct=round(float(fhir_val.get("overall_recovery_rate", 0.0)), 2),
        overall_accounted_rate_pct=round(float(fhir_val.get("overall_accounted_rate", 0.0)), 2),
        dhis2_truth_count=dhis2_truth,
        dhis2_recovered_count=dhis2_rec,
        dhis2_recovery_rate_pct=dhis2_rate,
        by_domain=domain_rows,
    )


def _collect_rejections_section(ws: Path) -> RejectionsSection:
    q_dir = ws / "data/quarantine"
    cause_counter: Counter[tuple[str, str, str, str]] = Counter()
    by_layer: dict[str, int] = {
        "raw_ingestion": 0,
        "silver_cleaning": 0,
        "canonical_model": 0,
        "fhir_transform": 0,
        "fhir_validation": 0,
    }

    if q_dir.exists():
        # 1. Raw quarantine JSON incidents
        for qjson in sorted(q_dir.glob("*.quarantine.json")):
            payload = json.loads(qjson.read_text(encoding="utf-8"))
            code = str(payload.get("error_code") or "RAW_CORRUPTED")
            msg = str(payload.get("reason") or payload.get("error_message") or code)
            cause_counter[
                ("raw_ingestion", "file", code, _normalize_rejection_cause(code, msg))
            ] += 1
            by_layer["raw_ingestion"] += 1

        # 2. Silver quarantine Parquet
        silver_q = q_dir / "silver_quarantine.parquet"
        if silver_q.exists():
            df = pd.read_parquet(silver_q)
            by_layer["silver_cleaning"] = len(df)
            for _, row in df.iterrows():
                ent = str(row.get("table_name") or "unknown")
                code = str(row.get("reason_code") or "SILVER_ERR")
                msg = str(row.get("error_message") or code)
                cause_counter[
                    ("silver_cleaning", ent, code, _normalize_rejection_cause(code, msg))
                ] += 1

        # 3. Canonical quarantine Parquet
        canon_q = q_dir / "canonical_quarantine.parquet"
        if canon_q.exists():
            df = pd.read_parquet(canon_q)
            by_layer["canonical_model"] = len(df)
            for _, row in df.iterrows():
                ent = str(row.get("entity_type") or "unknown")
                code = str(row.get("error_code") or "VAL_ERR_PYDANTIC")
                msg = str(row.get("error_message") or code)
                cause_counter[
                    ("canonical_model", ent, code, _normalize_rejection_cause(code, msg))
                ] += 1

        # 4. FHIR transform quarantine Parquet
        ft_q = q_dir / "fhir_transform_quarantine.parquet"
        if ft_q.exists():
            df = pd.read_parquet(ft_q)
            by_layer["fhir_transform"] = len(df)
            for _, row in df.iterrows():
                ent = str(row.get("entity_type") or "unknown")
                code = str(row.get("error_code") or "FHIR_MAP_ERR")
                msg = str(row.get("error_message") or code)
                cause_counter[
                    ("fhir_transform", ent, code, _normalize_rejection_cause(code, msg))
                ] += 1

        # 5. FHIR validation rejections Parquet
        fv_q = q_dir / "fhir_validation_rejections.parquet"
        if fv_q.exists():
            df = pd.read_parquet(fv_q)
            by_layer["fhir_validation"] = len(df)
            for _, row in df.iterrows():
                ent = str(row.get("resource_type") or "unknown")
                code = str(row.get("issue_code") or "FHIR_VAL_ERR")
                msg = str(row.get("message") or code)
                cause_counter[
                    ("fhir_validation", ent, code, _normalize_rejection_cause(code, msg))
                ] += 1

    total_rej = sum(by_layer.values())
    rows: list[RejectionCauseRow] = []
    for (layer, ent, code, cause), cnt in sorted(
        cause_counter.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1], kv[0][2])
    ):
        share = round((cnt / total_rej) * 100.0, 2) if total_rej > 0 else 0.0
        rows.append(
            RejectionCauseRow(
                layer=layer,
                entity_type=ent,
                error_code=code,
                normalized_cause=cause,
                count=cnt,
                share_pct=share,
            )
        )

    return RejectionsSection(
        total_rejected=total_rej,
        by_layer=by_layer,
        by_cause=rows,
    )


def _collect_terminology_section(ws: Path) -> TerminologySection:
    term = _load_json(ws / "docs/reports/terminology_mapping_report.json")
    omop_etl = _load_json(ws / "docs/reports/omop_etl_report.json")

    omop_by_dom: dict[str, dict[str, Any]] = defaultdict(dict)
    for m in omop_etl.get("concept_metrics_by_domain", []):
        if isinstance(m, dict) and m.get("domain"):
            omop_by_dom[str(m["domain"])] = m

    domains_raw = term.get("domains", {})
    if isinstance(domains_raw, dict):
        domain_items = list(domains_raw.values())
    elif isinstance(domains_raw, list):
        domain_items = domains_raw
    else:
        domain_items = []

    rows: list[TerminologyDomainRow] = []
    for d in sorted(domain_items, key=lambda x: str(x.get("domain", ""))):
        dom_name = str(d.get("domain", ""))
        om = omop_by_dom.get(dom_name, {})
        rows.append(
            TerminologyDomainRow(
                domain=dom_name,
                total_terms=int(d.get("total_terms", 0)),
                total_occurrences=int(d.get("total_occurrences", 0)),
                exact_count=int(d.get("exact_count", 0)),
                approximate_count=int(d.get("approximate_count", 0)),
                manual_review_count=int(d.get("manual_review_count", 0)),
                validated_count=int(d.get("validated_count", 0)),
                to_review_count=int(d.get("to_review_count", 0)),
                exact_rate_pct=round(float(d.get("exact_rate_pct", 0.0)), 2),
                mapping_rate_pct=round(float(d.get("mapping_rate_pct", 0.0)), 2),
                omop_total_rows=int(om.get("total_rows", 0)),
                omop_concept_zero_rows=int(om.get("concept_zero_rows", 0)),
                omop_concept_zero_rate_pct=round(float(om.get("concept_zero_rate", 0.0)), 2),
            )
        )

    return TerminologySection(
        total_distinct_terms=int(term.get("total_terms", 0)),
        total_clinical_occurrences=int(term.get("total_occurrences", 0)),
        threshold_rapidfuzz_pct=round(float(term.get("threshold", 85.0)), 2),
        overall_exact_rate_pct=round(float(term.get("overall_exact_rate_pct", 0.0)), 2),
        overall_mapping_rate_pct=round(float(term.get("overall_mapping_rate_pct", 0.0)), 2),
        overall_omop_concept_zero_rate_pct=round(
            float(omop_etl.get("overall_concept_zero_rate", 0.0)), 2
        ),
        by_domain=rows,
    )


def _collect_patient_matching_section(ws: Path) -> PatientMatchingSection:
    silver_patients_path = ws / "data/silver/patients.parquet"
    mpi_linkage_path = ws / "data/silver/patient_mpi_linkage.parquet"
    alt_log_path = ws / "data/degraded/alterations_log.parquet"

    patients_df = pd.read_parquet(silver_patients_path)
    silver_count = len(patients_df)

    if mpi_linkage_path.exists():
        mpi_df = pd.read_parquet(mpi_linkage_path)
        mpi_col = "mpi_id" if "mpi_id" in mpi_df.columns else mpi_df.columns[0]
        master_count = int(mpi_df[mpi_col].nunique())
    else:
        master_count = silver_count

    pairwise_preds, _ = run_linkage(
        patients_df,
        threshold_match=DEFAULT_THRESHOLD_MATCH,
        threshold_review=DEFAULT_THRESHOLD_REVIEW,
    )
    metrics = evaluate_linkage_against_ground_truth(
        pairwise_preds,
        str(alt_log_path),
        threshold_match=DEFAULT_THRESHOLD_MATCH,
    )

    total_possible_pairs = silver_count * (silver_count - 1) // 2
    tn_count = (
        metrics.tn
        if metrics.tn > 0
        else max(0, total_possible_pairs - metrics.tp - metrics.fp - metrics.fn)
    )

    return PatientMatchingSection(
        silver_input_records=silver_count,
        mpi_master_patients=master_count,
        duplicates_consolidated=max(0, silver_count - master_count),
        threshold_match=DEFAULT_THRESHOLD_MATCH,
        threshold_review=DEFAULT_THRESHOLD_REVIEW,
        ground_truth_duplicate_pairs=metrics.ground_truth_duplicates,
        detected_duplicate_pairs=metrics.detected_duplicates,
        tp=metrics.tp,
        fp=metrics.fp,
        fn=metrics.fn,
        tn=tn_count,
        precision_pct=round(metrics.precision * 100.0, 2),
        recall_pct=round(metrics.recall * 100.0, 2),
        f1_score_pct=round(metrics.f1_score * 100.0, 2),
    )


def collect_before_after_report(
    workspace_dir: Path,
    *,
    bootstrapped_from_clean: bool = False,
    bootstrap_commands_executed: int = 0,
) -> BeforeAfterReport:
    """Collecte et assemble l'intégralité du Rapport Avant / Après depuis `workspace_dir`."""
    ws = Path(workspace_dir).resolve()
    try:
        rel_ws = str(ws.relative_to(Path.cwd().resolve()))
        ws_label = "." if rel_ws == "" else rel_ws
    except ValueError:
        ws_label = str(ws)

    return BeforeAfterReport(
        generated_at=datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        workspace_dir=ws_label,
        bootstrapped_from_clean=bootstrapped_from_clean,
        bootstrap_commands_executed=bootstrap_commands_executed,
        quality=_collect_quality_section(ws),
        recovery=_collect_recovery_section(ws),
        rejections=_collect_rejections_section(ws),
        terminology=_collect_terminology_section(ws),
        patient_matching=_collect_patient_matching_section(ws),
    )
