"""Calcul reproductible du taux de récupération contre la vérité terrain et génération de rapports."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from src.validation.schemas import (
    DomainRecoveryMetrics,
    RejectionRecord,
    ValidationRunSummary,
)

REPORT_MD_FILENAME: str = "fhir_validation_report.md"
REPORT_JSON_FILENAME: str = "fhir_validation_report.json"

TRUTH_TABLE_TO_DOMAIN: list[tuple[str, str]] = [
    ("patients.parquet", "Patient"),
    ("encounters.parquet", "Encounter"),
    ("conditions.parquet", "Condition"),
    ("observations.parquet", "Observation"),
    ("prescriptions.parquet", "MedicationRequest"),
    ("immunizations.parquet", "Immunization"),
]

_ENTITY_ALIAS_TO_DOMAIN: dict[str, str] = {
    "patient": "Patient",
    "patients": "Patient",
    "encounter": "Encounter",
    "encounters": "Encounter",
    "condition": "Condition",
    "conditions": "Condition",
    "observation": "Observation",
    "observations": "Observation",
    "medication": "MedicationRequest",
    "medications": "MedicationRequest",
    "medicationrequest": "MedicationRequest",
    "prescription": "MedicationRequest",
    "prescriptions": "MedicationRequest",
    "immunization": "Immunization",
    "immunizations": "Immunization",
}


def _count_upstream_quarantine(quarantine_dir: Path) -> Counter[str]:
    """Agrège les rejets expliqués issus des couches amont (Silver, Canonique, Mapping FHIR)."""
    counts: Counter[str] = Counter()
    q_dir = Path(quarantine_dir)
    if not q_dir.exists():
        return counts

    sources: list[tuple[str, str]] = [
        ("silver_quarantine.parquet", "table_name"),
        ("canonical_quarantine.parquet", "entity_type"),
        ("fhir_transform_quarantine.parquet", "entity_type"),
    ]
    for filename, col_name in sources:
        path = q_dir / filename
        if not path.exists():
            continue
        table = pq.read_table(path)
        if col_name not in table.column_names:
            continue
        for val in table[col_name].to_pylist():
            key = str(val or "").strip().lower()
            domain = _ENTITY_ALIAS_TO_DOMAIN.get(key)
            if domain:
                counts[domain] += 1
    return counts


def compute_recovery_metrics(
    validated_resources: list[dict[str, Any]],
    validation_rejections: list[RejectionRecord],
    truth_dir: Path,
    quarantine_dir: Path,
) -> tuple[list[DomainRecoveryMetrics], float, float, int, int]:
    """Calcule le taux de récupération de la couche finale validée contre `data/truth/`.

    Prend en compte :
    - l'assemblage des observations composées (`Observation.component`, ex. panel tension
      artérielle `85354-9` couvrant 2 lignes PAS/PAD de vérité terrain) ;
    - les rejets expliqués des quarantaines amont et de la validation HL7/IG ;
    - les indicateurs agrégés DHIS2 (`MeasureReport.group` face à `data/truth/dhis2/`).

    Returns:
        Tuple `(metrics_par_domaine, taux_recup_global, taux_comptabilise_global,
        dhis2_valides, dhis2_verite_terrain)`.
    """
    t_dir = Path(truth_dir)
    validated_counts: Counter[str] = Counter()
    equivalent_truth_counts: Counter[str] = Counter()
    dhis2_validated = 0

    for res in validated_resources:
        rt = str(res.get("resourceType") or "")
        validated_counts[rt] += 1
        if rt == "Observation":
            components = res.get("component")
            if isinstance(components, list) and len(components) >= 2:
                equivalent_truth_counts[rt] += len(components)
            else:
                equivalent_truth_counts[rt] += 1
        elif rt == "MeasureReport":
            groups = res.get("group")
            if isinstance(groups, list):
                dhis2_validated += len(groups)
        else:
            equivalent_truth_counts[rt] += 1

    upstream_q = _count_upstream_quarantine(quarantine_dir)

    # Déduplication par ressource rejetée (une ressource pouvant avoir plusieurs erreurs)
    val_rejected_unique: set[tuple[str, str, str, int]] = set()
    val_q_by_domain: Counter[str] = Counter()
    for rej in validation_rejections:
        key = (rej.bundle_file, rej.resource_type, rej.resource_id, rej.entry_index)
        if key not in val_rejected_unique:
            val_rejected_unique.add(key)
            domain = _ENTITY_ALIAS_TO_DOMAIN.get(rej.resource_type.lower(), rej.resource_type)
            val_q_by_domain[domain] += 1

    metrics: list[DomainRecoveryMetrics] = []
    total_truth = 0
    total_equiv_recovered = 0
    total_accounted = 0

    for parquet_name, domain in TRUTH_TABLE_TO_DOMAIN:
        truth_path = t_dir / parquet_name
        if not truth_path.exists():
            continue
        truth_count = pq.read_table(truth_path).num_rows
        val_fhir = validated_counts[domain]
        equiv_rec = equivalent_truth_counts[domain]
        up_q = upstream_q[domain]
        val_q = val_q_by_domain[domain]

        m = DomainRecoveryMetrics(
            domain=domain,
            truth_count=truth_count,
            validated_fhir_count=val_fhir,
            equivalent_truth_recovered=equiv_rec,
            quarantined_upstream_count=up_q,
            quarantined_validation_count=val_q,
        )
        metrics.append(m)
        total_truth += truth_count
        total_equiv_recovered += min(truth_count, equiv_rec)
        total_accounted += min(truth_count, equiv_rec + up_q + val_q)

    overall_recovery = (
        round((total_equiv_recovered / total_truth) * 100.0, 2) if total_truth > 0 else 100.0
    )
    overall_accounted = (
        round((total_accounted / total_truth) * 100.0, 2) if total_truth > 0 else 100.0
    )

    dhis2_truth = 0
    dhis2_truth_path = t_dir / "dhis2" / "dhis2_data_values.parquet"
    if dhis2_truth_path.exists():
        dhis2_truth = pq.read_table(dhis2_truth_path).num_rows

    return metrics, overall_recovery, overall_accounted, dhis2_validated, dhis2_truth


def generate_validation_reports(
    summary: ValidationRunSummary,
    rejections: list[RejectionRecord],
    report_dir: Path,
) -> tuple[Path, Path]:
    """Génère les rapports Markdown et JSON déterministes de l'Étape 13."""
    r_dir = Path(report_dir)
    r_dir.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "engine_used": summary.engine_used,
        "bundles_scanned": summary.bundles_scanned,
        "total_resources_scanned": summary.total_resources_scanned,
        "valid_resources_count": summary.valid_resources_count,
        "quarantined_resources_count": summary.quarantined_resources_count,
        "messages": {
            "error": summary.error_count,
            "warning": summary.warning_count,
            "information": summary.information_count,
        },
        "final_bundles_written": summary.final_bundles_written,
        "overall_recovery_rate": summary.overall_recovery_rate,
        "overall_accounted_rate": summary.overall_accounted_rate,
        "dhis2_indicators": {
            "validated": summary.dhis2_indicators_validated,
            "truth": summary.dhis2_indicators_truth,
            "recovery_rate": (
                round(
                    (summary.dhis2_indicators_validated / summary.dhis2_indicators_truth) * 100.0, 2
                )
                if summary.dhis2_indicators_truth > 0
                else 100.0
            ),
        },
        "recovery_by_domain": [
            {
                "domain": m.domain,
                "truth_count": m.truth_count,
                "validated_fhir_count": m.validated_fhir_count,
                "equivalent_truth_recovered": m.equivalent_truth_recovered,
                "quarantined_upstream_count": m.quarantined_upstream_count,
                "quarantined_validation_count": m.quarantined_validation_count,
                "recovery_rate": m.recovery_rate,
                "accounted_rate": m.accounted_rate,
            }
            for m in summary.recovery_metrics
        ],
        "rejections_count": len(rejections),
        "rejections_sample": [
            {
                "bundle_file": r.bundle_file,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "issue_code": r.issue_code,
                "fhir_path": r.fhir_path,
                "message": r.message,
            }
            for r in rejections[:50]
        ],
    }

    json_path = r_dir / REPORT_JSON_FILENAME
    json_path.write_text(
        json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    dhis2_rate = payload["dhis2_indicators"]["recovery_rate"]
    lines: list[str] = [
        "# Rapport de Validation Officielle FHIR R4 et Quarantaine (Étape 13)",
        "",
        "## 1. Synthèse de la Validation",
        "",
        f"- **Moteur exécuté** : `{summary.engine_used}`",
        f"- **Bundles analysés** : `{summary.bundles_scanned}`",
        f"- **Ressources analysées** : `{summary.total_resources_scanned}`",
        f"- **Ressources validées (couche finale 0 erreur)** : `{summary.valid_resources_count}`",
        f"- **Ressources isolées en quarantaine** : `{summary.quarantined_resources_count}`",
        f"- **Messages classés** : `{summary.error_count}` erreur(s), "
        f"`{summary.warning_count}` avertissement(s), `{summary.information_count}` information(s)",
        f"- **Bundles écrits en couche finale** : `{summary.final_bundles_written}`",
        "",
        "## 2. Taux de Récupération contre la Vérité Terrain (`data/truth/`)",
        "",
        "| Domaine Clinique | Vérité Terrain | FHIR Validées | Équiv. Mesures | Quarantaine Amont | Rejets Validation | Taux Récupération | Taux Expliqué |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in summary.recovery_metrics:
        lines.append(
            f"| **{m.domain}** | {m.truth_count} | {m.validated_fhir_count} | "
            f"{m.equivalent_truth_recovered} | {m.quarantined_upstream_count} | "
            f"{m.quarantined_validation_count} | **{m.recovery_rate:.2f}%** | **{m.accounted_rate:.2f}%** |"
        )
    lines.extend(
        [
            "",
            f"- **Taux global de récupération clinique** : **{summary.overall_recovery_rate:.2f}%**",
            f"- **Taux global comptabilisé (validées + quarantaines expliquées)** : **{summary.overall_accounted_rate:.2f}%**",
            f"- **Agrégats DHIS2 (`MeasureReport`)** : `{summary.dhis2_indicators_validated}` / "
            f"`{summary.dhis2_indicators_truth}` (**{dhis2_rate:.2f}%**)",
            "",
            "## 3. Registre des Rejets de Validation",
            "",
        ]
    )
    if not rejections:
        lines.append("Aucun rejet de validation détecté : **0 ressource en erreur**.")
    else:
        lines.extend(
            [
                "| Bundle | Ressource | Code | Chemin FHIRPath | Message |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for r in rejections[:50]:
            lines.append(
                f"| `{r.bundle_file}` | `{r.resource_type}/{r.resource_id}` | "
                f"`{r.issue_code}` | `{r.fhir_path}` | {r.message} |"
            )

    md_path = r_dir / REPORT_MD_FILENAME
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return md_path, json_path
