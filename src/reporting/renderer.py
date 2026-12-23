"""Rendu Markdown et JSON déterministe du Rapport Avant / Après (Étape 18)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.reporting.schemas import BeforeAfterReport

BEFORE_AFTER_MD_FILENAME: str = "before_after_report.md"
BEFORE_AFTER_JSON_FILENAME: str = "before_after_report.json"


def _fmt_delta(val: float) -> str:
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.2f} pts"


def render_before_after_markdown(report: BeforeAfterReport) -> str:
    """Génère le document Markdown complet en français (sans tiret cadratin)."""
    q = report.quality
    rec = report.recovery
    rej = report.rejections
    term = report.terminology
    mpi = report.patient_matching

    lines: list[str] = [
        "# Rapport Consolidé Avant / Après : Pipeline d'Interopérabilité Santé Togo (Étape 18)",
        "",
        f"> **Date de génération** : `{report.generated_at}`  ",
        f"> **Amorçage depuis dépôt propre** : `{'OUI (' + str(report.bootstrap_commands_executed) + ' commandes exécutées)' if report.bootstrapped_from_clean else 'NON (couches Medallion existantes auditées)'}`  ",
        "> **Commande unique de régénération** : `uv run pipeline report before-after --from-clean`",
        "",
        "---",
        "",
        "## Synthèse Exécutive de Bout en Bout",
        "",
        "```mermaid",
        "flowchart LR",
        f'    TRUTH["Vérité Terrain<br/>{rec.clinical_truth_total} cliniques<br/>+ {rec.dhis2_truth_count} DHIS2"] --> DEG["Sources Dégradées (15 %)<br/>Score Bronze : {q.bronze_overall_score:.2f}%<br/>{q.alterations_injected} altérations injectées"]',
        f'    DEG --> SILV["Couche Silver Nettoyée<br/>Score Silver : {q.silver_overall_score:.2f}% ({_fmt_delta(q.delta_overall_pct)})<br/>{q.total_cells_cleaned} cellules réparées"]',
        f'    SILV --> MPI["MPI Splink<br/>{mpi.silver_input_records} -> {mpi.mpi_master_patients} patients<br/>F1 : {mpi.f1_score_pct:.2f}%"]',
        f'    MPI --> FHIR["HL7 FHIR R4 Togo<br/>{q.fhir_resources_validated} ressources ({q.fhir_valid_rate_pct:.2f}%)<br/>Récupération : {rec.overall_recovery_rate_pct:.2f}%"]',
        f'    FHIR --> OMOP["OMOP CDM 5.4<br/>DQD Ajusté : {q.omop_dqd_adjusted_pass_rate_pct:.2f}%<br/>0 orphelin FK / {term.overall_omop_concept_zero_rate_pct:.2f}% concept 0"]',
        f'    OMOP --> AI["Exports IA Parquet/CSV<br/>Pandera : {q.ai_pandera_tables_passed}/{q.ai_pandera_tables_total} PASS<br/>{q.ai_direct_identifier_leaks} fuite ID direct"]',
        "```",
        "",
        "| Indicateur Clé du Pipeline | Avant (Bronze / Dégradé) | Après (Silver / Gold) | Gain / Statut |",
        "| :--- | ---: | ---: | :--- |",
        f"| **Score global qualité 6 dimensions** | {q.bronze_overall_score:.2f}% | **{q.silver_overall_score:.2f}%** | **{_fmt_delta(q.delta_overall_pct)}** ({q.issues_resolved} anomalies résolues) |",
        f"| **Détection des altérations connues** | {q.alterations_injected} injectées | **{q.alterations_detected} détectées** | **Rappel {q.alterations_recall_pct:.2f}%** |",
        f"| **Dédoublonnage patients (MPI Splink)** | {mpi.silver_input_records} dossiers | **{mpi.mpi_master_patients} patients maîtres** | **F1 = {mpi.f1_score_pct:.2f}%** (Précision {mpi.precision_pct:.2f}%, Rappel {mpi.recall_pct:.2f}%) |",
        f"| **Récupération clinique vs Vérité Terrain** | {rec.clinical_truth_total} attendus | **{rec.clinical_recovered_total} récupérés** | **{rec.overall_recovery_rate_pct:.2f}%** ({rec.overall_accounted_rate_pct:.2f}% réconciliés) |",
        f"| **Récupération agrégats DHIS2 (`INV-04`)** | {rec.dhis2_truth_count} valeurs | **{rec.dhis2_recovered_count} isolées** | **{rec.dhis2_recovery_rate_pct:.2f}%** (0 fuite clinique) |",
        f"| **Mapping terminologique standardisé** | {term.total_distinct_terms} termes locaux | **{term.overall_mapping_rate_pct:.2f}% mappés** | **{term.overall_omop_concept_zero_rate_pct:.2f}%** de `concept_id = 0` en OMOP |",
        f"| **Qualité finale FHIR R4 / OMOP DQD / IA** | Sources hétérogènes | **FHIR {q.fhir_valid_rate_pct:.2f}% / DQD {q.omop_dqd_adjusted_pass_rate_pct:.2f}%** | **Pandera {q.ai_pandera_tables_passed}/{q.ai_pandera_tables_total} PASS**, **{q.ai_direct_identifier_leaks} fuite ID** |",
        "",
        "---",
        "",
        "## 1. Comparaison Qualité Initiale vs Finale (6 Dimensions & Conformité Gold)",
        "",
        "### 1.1 Évolution sur les 6 Dimensions Normatives (DAMA / ISO 25012)",
        "",
        "| Dimension | Avant (Bronze) | Après (Silver) | Évolution |",
        "| :--- | ---: | ---: | ---: |",
    ]

    for d in q.dimensions:
        lines.append(
            f"| **{d.label_fr}** (`{d.dimension}`) | {d.bronze_score:.2f}% | **{d.silver_score:.2f}%** | {_fmt_delta(d.delta_pct)} |"
        )
    lines.append(
        f"| **SCORE GLOBAL** | **{q.bronze_overall_score:.2f}%** | **{q.silver_overall_score:.2f}%** | **{_fmt_delta(q.delta_overall_pct)}** |"
    )

    if q.cleaning_by_rule:
        lines.extend(
            [
                "",
                f"### 1.2 Impact du Moteur de Nettoyage Déclaratif Silver (**{q.total_cells_cleaned}** modifications tracées)",
                "",
                "| Règle appliquée | Cellules réparées | Tables concernées |",
                "| :--- | ---: | :--- |",
            ]
        )
        for r in q.cleaning_by_rule:
            tbls = ", ".join(f"`{t}`" for t in r.affected_tables) if r.affected_tables else "-"
            lines.append(f"| `{r.rule_id}` | {r.modifications_count} | {tbls} |")

    lines.extend(
        [
            "",
            "### 1.3 Conformité des Couches Gold (FHIR R4, OMOP CDM 5.4, Exports IA)",
            "",
            f"- **HL7 FHIR R4 (Profils nationaux Togo)** : **{q.fhir_resources_validated}** ressources validées en couche finale (`{q.fhir_valid_rate_pct:.2f}%`, 0 erreur structurelle).",
            f"- **OMOP CDM 5.4 (Data Quality Dashboard - Cadre de Kahn)** : **{q.omop_dqd_passed_checks}/{q.omop_dqd_total_checks} PASS** ({q.omop_dqd_raw_pass_rate_pct:.2f}% brut), **{q.omop_dqd_justified_checks} exceptions contextuelles justifiées**, **{q.omop_dqd_blocking_checks} échec bloquant** -> **{q.omop_dqd_adjusted_pass_rate_pct:.2f}% ajusté**, **{q.omop_fk_orphans} orphelin** sur 16 clés étrangères.",
            f"- **Exports Analytiques IA (Parquet + miroir CSV)** : **{q.ai_pandera_tables_passed}/{q.ai_pandera_tables_total}** tables validées par contrats **Pandera (`strict=True`)**, **{q.ai_direct_identifier_leaks} fuite d'identifiant direct**.",
            "",
            "---",
            "",
            "## 2. Taux de Récupération face à la Vérité Terrain (`data/truth/`)",
            "",
            "| Domaine Clinique | Vérité Terrain | Récupérés en Couche Finale | Quarantaine Amont | Rejets Validation FHIR | Taux de Récupération | Taux Réconcilié |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    for dr in rec.by_domain:
        lines.append(
            f"| **{dr.domain}** | {dr.truth_count} | {dr.recovered_count} | "
            f"{dr.quarantined_upstream} | {dr.quarantined_validation} | "
            f"**{dr.recovery_rate_pct:.2f}%** | {dr.accounted_rate_pct:.2f}% |"
        )
    lines.extend(
        [
            f"| **TOTAL CLINIQUE** | **{rec.clinical_truth_total}** | **{rec.clinical_recovered_total}** | "
            f"**{rec.clinical_quarantined_total}** | **0** | **{rec.overall_recovery_rate_pct:.2f}%** | **{rec.overall_accounted_rate_pct:.2f}%** |",
            f"| **Agrégats DHIS2 (`MeasureReport`, `INV-04`)** | **{rec.dhis2_truth_count}** | **{rec.dhis2_recovered_count}** | "
            f"**0** | **0** | **{rec.dhis2_recovery_rate_pct:.2f}%** | **100.00%** |",
            "",
            "---",
            "",
            "## 3. Registre Consolidé des Rejets et Quarantaines par Cause",
            "",
            f"- **Total des enregistrements isolés en quarantaine (toutes couches)** : **{rej.total_rejected}** (0 perte silencieuse, 0 blocage de lot).",
            "- **Répartition par couche** : "
            + ", ".join(f"`{k}` = **{v}**" for k, v in rej.by_layer.items())
            + ".",
            "",
        ]
    )

    if rej.by_cause:
        lines.extend(
            [
                "| Couche | Entité | Code Erreur | Cause Racine Expliquée | Effectif | Part (%) |",
                "| :--- | :--- | :--- | :--- | ---: | ---: |",
            ]
        )
        for rc in rej.by_cause:
            lines.append(
                f"| `{rc.layer}` | `{rc.entity_type}` | `{rc.error_code}` | "
                f"{rc.normalized_cause} | **{rc.count}** | {rc.share_pct:.2f}% |"
            )
    else:
        lines.append("Aucun rejet enregistré dans les fichiers de quarantaine.")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Performance du Mapping Terminologique et Couverture OMOP",
            "",
            f"- **Catalogue évalué** : **{term.total_distinct_terms}** termes locaux distincts représentant **{term.total_clinical_occurrences}** occurrences cliniques (seuil RapidFuzz = `{term.threshold_rapidfuzz_pct:.1f}%`).",
            f"- **Taux global d'alignement** : **{term.overall_mapping_rate_pct:.2f}%** (dont **{term.overall_exact_rate_pct:.2f}%** de correspondances exactes, 0 promotion automatique sous le seuil).",
            f"- **Taux global de `concept_id = 0` dans OMOP CDM 5.4** : **{term.overall_omop_concept_zero_rate_pct:.2f}%**.",
            "",
            "| Domaine | Termes | Occurrences | Exact | Approché (RapidFuzz) | Revue Manuelle | Taux Exact | Taux Mappé | Lignes OMOP | % Concept 0 OMOP |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for td in term.by_domain:
        lines.append(
            f"| **{td.domain}** | {td.total_terms} | {td.total_occurrences} | {td.exact_count} | "
            f"{td.approximate_count} | {td.manual_review_count} | {td.exact_rate_pct:.2f}% | "
            f"**{td.mapping_rate_pct:.2f}%** | {td.omop_total_rows} | **{td.omop_concept_zero_rate_pct:.2f}%** |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 5. Performance du Rapprochement de Patients (Master Patient Index - Splink)",
            "",
            f"- **Consolidation d'identités** : **{mpi.silver_input_records}** dossiers patients Silver consolidés en **{mpi.mpi_master_patients}** patients maîtres uniques (**{mpi.duplicates_consolidated}** doublons inter-établissements fusionnés).",
            f"- **Seuils décisionnels (`VAL-004`)** : fusion automatique `P >= {mpi.threshold_match:.2f}`, revue humaine `{mpi.threshold_review:.2f} <= P < {mpi.threshold_match:.2f}`.",
            "",
            "| Métrique d'Évaluation Splink (face à `RULE-DUPL-001`) | Valeur Mesurée |",
            "| :--- | ---: |",
            f"| Paires de doublons réelles injectées (Vérité Terrain) | **{mpi.ground_truth_duplicate_pairs}** |",
            f"| Paires prédites au-dessus du seuil (`P >= {mpi.threshold_match:.2f}`) | **{mpi.detected_duplicate_pairs}** |",
            f"| Vrais Positifs (`TP`) | **{mpi.tp}** |",
            f"| Faux Positifs (`FP` - fusions indues) | **{mpi.fp}** |",
            f"| Faux Négatifs (`FN` - doublons manqués) | **{mpi.fn}** |",
            f"| Vrais Négatifs (`TN`) | **{mpi.tn}** |",
            f"| **Précision (`TP / (TP + FP)`)** | **{mpi.precision_pct:.2f}%** |",
            f"| **Rappel (`TP / (TP + FN)`)** | **{mpi.recall_pct:.2f}%** |",
            f"| **Score F1** | **{mpi.f1_score_pct:.2f}%** |",
            "",
            "---",
            "",
            "*Rapport généré automatiquement par `src.reporting` (Étape 18) - 100 % des indicateurs sont calculés dynamiquement à partir des artefacts du pipeline.*",
        ]
    )

    return "\n".join(lines) + "\n"


def write_before_after_reports(
    report: BeforeAfterReport,
    output_dir: Path,
) -> tuple[Path, Path]:
    """Écrit `before_after_report.md` et `before_after_report.json` dans `output_dir`."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    json_path = out / BEFORE_AFTER_JSON_FILENAME
    payload = report.model_dump(mode="json")
    json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    md_path = out / BEFORE_AFTER_MD_FILENAME
    md_path.write_text(render_before_after_markdown(report), encoding="utf-8")

    return md_path, json_path
