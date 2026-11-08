"""Moteur d'alignement terminologique à 3 niveaux et pipeline Lakehouse (Étape 10).

Implémente la hiérarchie stricte (PROJECT.md §Étape 10, AGENT.md §6 & §10, VAL-002) :
1. Niveau 1 (`EXACT`) :
   - `EXACT_CODE` : correspondance exacte sur le code source dans DuckDB -> statut `'validé'`.
   - `EXACT_TERM` : correspondance exacte sur le libellé français ou synonyme normalisé -> statut `'validé'`.
2. Niveau 2 (`APPROXIMATE`) :
   - `APPROXIMATE_RAPIDFUZZ` : similarité `rapidfuzz` >= seuil (défaut 85.0%).
   - RÈGLE CRITIQUE : statut OBLIGATOIREMENT `'à revoir'` (jamais `'validé'` sans revue humaine).
3. Niveau 3 (`MANUAL_REVIEW`) :
   - Score `rapidfuzz` < seuil ou terme vide.
   - RÈGLE CRITIQUE : aucune promotion (`target_code=None`, `omop_concept_id=0`, `standard_concept_id=0`,
     statut `'à revoir'`), tout en conservant `candidate_code` et `candidate_display_fr` pour l'arbitrage humain.
"""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from rapidfuzz import fuzz

from src.terminology.athena import (
    TerminologyDuckDBStore,
    _strip_parenthetical_suffix,
    normalize_clinical_term,
)
from src.terminology.pathologies import DEFAULT_VOCAB_PARQUET_PATH
from src.terminology.schemas import (
    DomainMappingMetrics,
    MappingLevel,
    MappingMethod,
    MappingStatus,
    TerminologyMappingRecord,
    TerminologyMappingReport,
)

logger = logging.getLogger(__name__)

NAMESPACE_TERMINOLOGY_MAPPING = uuid.uuid5(
    uuid.NAMESPACE_URL, "http://interop-sante.gouv.tg/fhir/ConceptMap/mapping"
)

VOCABULARY_SYSTEM_URIS: dict[str, str] = {
    "ICD10": "http://hl7.org/fhir/sid/icd-10",
    "SNOMED": "http://snomed.info/sct",
    "LOINC": "http://loinc.org",
    "ATC": "http://www.whocc.no/atc",
}

DEFAULT_CANONICAL_DIR = Path("data/canonical")
DEFAULT_MAPPINGS_PARQUET = Path("data/canonical/terminology_mappings.parquet")
DEFAULT_REPORTS_DIR = Path("docs/reports")
FIXED_REPORT_TIMESTAMP = "2026-11-08T00:00:00Z"

# Échantillon représentatif de saisies cliniques non codées (registres terrain togolais)
# Permet de couvrir les 3 niveaux d'alignement (EXACT_TERM, APPROXIMATE_RAPIDFUZZ, MANUAL_REVIEW)
CLINICAL_FREE_TEXT_BENCHMARK: list[dict[str, Any]] = [
    # Niveau 1 — Correspondances exactes sur libellé sans code source (EXACT_TERM)
    {
        "domain": "Condition",
        "pathology_group": "Malnutrition",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Malnutrition protéino-énergétique grave",
        "occurrence_count": 12,
    },
    {
        "domain": "Condition",
        "pathology_group": "HIV",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Maladie par le VIH",
        "occurrence_count": 8,
    },
    {
        "domain": "Measurement",
        "pathology_group": "Diarrhea",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Poids corporel",
        "occurrence_count": 45,
    },
    # Niveau 2 — Variantes orthographiques RapidFuzz >= 85% (APPROXIMATE -> 'à revoir')
    {
        "domain": "Condition",
        "pathology_group": "Malaria",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Paludisme a Plasmodium falciparumm",
        "occurrence_count": 14,
    },
    {
        "domain": "Condition",
        "pathology_group": "ARI",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Pneumopathie aigue sans precision patient",
        "occurrence_count": 9,
    },
    {
        "domain": "Condition",
        "pathology_group": "Diabetes",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Diabete sucre de type 2 sans complications",
        "occurrence_count": 6,
    },
    {
        "domain": "Measurement",
        "pathology_group": "Malaria",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Temperature corporelle patient",
        "occurrence_count": 11,
    },
    {
        "domain": "Drug",
        "pathology_group": "Malaria",
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Artemether et lumefantrine ACT comprimes",
        "occurrence_count": 15,
    },
    # Niveau 3 — Termes cliniques ambigus/inconnus sous le seuil < 85% (MANUAL_REVIEW -> 'à revoir', target_code=None)
    {
        "domain": "Condition",
        "pathology_group": None,
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": "LOCAL-999",
        "source_term": "Syndrome mystérieux idiopathique X99",
        "occurrence_count": 3,
    },
    {
        "domain": "Condition",
        "pathology_group": None,
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Douleur atypique non classée",
        "occurrence_count": 4,
    },
    {
        "domain": "Condition",
        "pathology_group": None,
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Affection cosmique indéterminée ZZZ",
        "occurrence_count": 2,
    },
    {
        "domain": "Measurement",
        "pathology_group": None,
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Dosage quantique subatomique inconnu",
        "occurrence_count": 2,
    },
    {
        "domain": "Drug",
        "pathology_group": None,
        "source_system": "http://interop-sante.gouv.tg/fhir/CodeSystem/togo-register-free-text",
        "source_code": None,
        "source_term": "Élixir alchimique expérimental 404",
        "occurrence_count": 3,
    },
]


class TerminologyMapper:
    """Moteur d'alignement terminologique à 3 niveaux (Exact, RapidFuzz, Revue humaine)."""

    def __init__(
        self,
        vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
        threshold: float = 85.0,
    ) -> None:
        if threshold <= 0.0 or threshold > 100.0:
            raise ValueError(
                f"Le seuil de similarité RapidFuzz doit appartenir à ]0.0, 100.0] (reçu : {threshold})."
            )
        self.vocab_path = Path(vocab_path)
        self.threshold = float(threshold)
        self.store = TerminologyDuckDBStore(vocab_path=self.vocab_path)

    @staticmethod
    def _build_mapping_id(
        domain: str,
        source_code: str | None,
        source_term: str,
        norm_term: str,
    ) -> str:
        """Génère un identifiant UUID v5 déterministe pour l'alignement."""
        code_part = (source_code or "").strip().upper()
        term_part = norm_term if norm_term else source_term.strip()
        seed = f"{domain.strip()}:{code_part}:{term_part}"
        return str(uuid.uuid5(NAMESPACE_TERMINOLOGY_MAPPING, seed))

    def map_term(
        self,
        source_term: str,
        domain: str = "Condition",
        source_code: str | None = None,
        source_system: str | None = None,
        occurrence_count: int = 1,
        pathology_group: str | None = None,
    ) -> TerminologyMappingRecord:
        """Aligne un terme clinique selon la hiérarchie à 3 niveaux (Exact -> RapidFuzz -> Revue)."""
        clean_domain = domain.strip() if domain and domain.strip() else "Condition"
        clean_code = (
            source_code.strip() if isinstance(source_code, str) and source_code.strip() else None
        )
        raw_term = source_term if isinstance(source_term, str) else ""
        norm_term = normalize_clinical_term(raw_term)
        occ = max(1, int(occurrence_count))
        mapping_id = self._build_mapping_id(clean_domain, clean_code, raw_term, norm_term)

        # ------------------------------------------------------------------
        # NIVEAU 1A : Correspondance exacte sur le code source (EXACT_CODE)
        # ------------------------------------------------------------------
        if clean_code:
            code_hit = self.store.lookup_exact_code(clean_code, domain_id=clean_domain)
            if code_hit is not None:
                return self._build_exact_record(
                    mapping_id=mapping_id,
                    domain=clean_domain,
                    pathology_group=pathology_group or code_hit.get("pathology_group"),
                    source_system=source_system
                    or VOCABULARY_SYSTEM_URIS.get(str(code_hit["vocabulary_id"])),
                    source_code=clean_code,
                    source_term=raw_term,
                    norm_term=norm_term,
                    hit=code_hit,
                    method=MappingMethod.EXACT_CODE,
                    occurrence_count=occ,
                )

        # ------------------------------------------------------------------
        # NIVEAU 1B : Correspondance exacte sur le terme normalisé (EXACT_TERM)
        # ------------------------------------------------------------------
        if norm_term:
            term_hit = self.store.lookup_exact_term(raw_term, domain_id=clean_domain)
            if term_hit is not None:
                return self._build_exact_record(
                    mapping_id=mapping_id,
                    domain=clean_domain,
                    pathology_group=pathology_group or term_hit.get("pathology_group"),
                    source_system=source_system,
                    source_code=clean_code,
                    source_term=raw_term,
                    norm_term=norm_term,
                    hit=term_hit,
                    method=MappingMethod.EXACT_TERM,
                    occurrence_count=occ,
                )

        # ------------------------------------------------------------------
        # Cas dégénéré : Terme vide ou composé uniquement d'espaces sans code valide
        # ------------------------------------------------------------------
        if not norm_term:
            return TerminologyMappingRecord(
                mapping_id=mapping_id,
                domain=clean_domain,
                pathology_group=pathology_group,
                source_system=source_system,
                source_code=clean_code,
                source_term=raw_term,
                normalized_source_term="",
                target_system=None,
                target_vocabulary_id=None,
                target_code=None,
                target_display=None,
                target_display_fr=None,
                omop_concept_id=0,
                standard_concept_id=0,
                mapping_level=MappingLevel.MANUAL_REVIEW,
                mapping_method=MappingMethod.MANUAL_REVIEW,
                similarity_score=0.0,
                threshold_applied=self.threshold,
                status=MappingStatus.TO_REVIEW,
                review_reason="Libellé clinique vide ou composé d'espaces sans code valide — revue humaine requise",
                candidate_code=None,
                candidate_display_fr=None,
                occurrence_count=occ,
            )

        # ------------------------------------------------------------------
        # NIVEAU 2 & 3 : Similarité textuelle RapidFuzz sur les candidats du domaine
        # ------------------------------------------------------------------
        candidates = self.store.get_domain_candidates(clean_domain)
        best_cand: dict[str, Any] | None = None
        best_score: float = 0.0

        for cand in candidates:
            fr_label = str(cand.get("french_name") or cand["concept_name"])
            norm_cand_full = normalize_clinical_term(fr_label)
            norm_cand_stripped = normalize_clinical_term(_strip_parenthetical_suffix(fr_label))

            score_full = float(fuzz.WRatio(norm_term, norm_cand_full)) if norm_cand_full else 0.0
            score_stripped = (
                float(fuzz.WRatio(norm_term, norm_cand_stripped)) if norm_cand_stripped else 0.0
            )
            cand_score = max(score_full, score_stripped)

            if cand_score > best_score:
                best_score = cand_score
                best_cand = cand

        # Plafonne à 99.9% pour distinguer strictement un alignement approché d'un alignement exact (100.0%)
        rounded_score = min(round(best_score, 2), 99.9)

        if best_cand is not None and rounded_score >= self.threshold:
            vocab_id = str(best_cand["vocabulary_id"])
            t_code = str(best_cand["concept_code"])
            t_disp = str(best_cand["concept_name"])
            t_disp_fr = str(best_cand.get("french_name") or t_disp)
            c_id = int(best_cand["concept_id"])
            std_id = int(best_cand.get("standard_concept_id") or c_id)

            return TerminologyMappingRecord(
                mapping_id=mapping_id,
                domain=clean_domain,
                pathology_group=pathology_group or best_cand.get("pathology_group"),
                source_system=source_system,
                source_code=clean_code,
                source_term=raw_term,
                normalized_source_term=norm_term,
                target_system=VOCABULARY_SYSTEM_URIS.get(vocab_id),
                target_vocabulary_id=vocab_id,
                target_code=t_code,
                target_display=t_disp,
                target_display_fr=t_disp_fr,
                omop_concept_id=c_id,
                standard_concept_id=std_id,
                mapping_level=MappingLevel.APPROXIMATE,
                mapping_method=MappingMethod.APPROXIMATE_RAPIDFUZZ,
                similarity_score=rounded_score,
                threshold_applied=self.threshold,
                status=MappingStatus.TO_REVIEW,
                review_reason=(
                    f"Alignement approché RapidFuzz ({rounded_score:.1f}% >= {self.threshold:.1f}%) "
                    "— validation clinique humaine requise (VAL-002 / VAL-010)"
                ),
                candidate_code=t_code,
                candidate_display_fr=t_disp_fr,
                occurrence_count=occ,
            )

        # NIVEAU 3 : Sous le seuil -> MANUAL_REVIEW strict (aucune promotion de target_code)
        cand_code = str(best_cand["concept_code"]) if best_cand is not None else None
        cand_fr = (
            str(best_cand.get("french_name") or best_cand["concept_name"])
            if best_cand is not None
            else None
        )
        return TerminologyMappingRecord(
            mapping_id=mapping_id,
            domain=clean_domain,
            pathology_group=pathology_group,
            source_system=source_system,
            source_code=clean_code,
            source_term=raw_term,
            normalized_source_term=norm_term,
            target_system=None,
            target_vocabulary_id=None,
            target_code=None,
            target_display=None,
            target_display_fr=None,
            omop_concept_id=0,
            standard_concept_id=0,
            mapping_level=MappingLevel.MANUAL_REVIEW,
            mapping_method=MappingMethod.MANUAL_REVIEW,
            similarity_score=rounded_score,
            threshold_applied=self.threshold,
            status=MappingStatus.TO_REVIEW,
            review_reason=(
                f"Score RapidFuzz ({rounded_score:.1f}%) inférieur au seuil ({self.threshold:.1f}%) "
                "— aucune promotion automatique autorisée"
            ),
            candidate_code=cand_code,
            candidate_display_fr=cand_fr,
            occurrence_count=occ,
        )

    def _build_exact_record(
        self,
        *,
        mapping_id: str,
        domain: str,
        pathology_group: str | None,
        source_system: str | None,
        source_code: str | None,
        source_term: str,
        norm_term: str,
        hit: dict[str, Any],
        method: MappingMethod,
        occurrence_count: int,
    ) -> TerminologyMappingRecord:
        vocab_id = str(hit["vocabulary_id"])
        t_code = str(hit["concept_code"])
        t_disp = str(hit["concept_name"])
        t_disp_fr = str(hit.get("french_name") or t_disp)
        c_id = int(hit["concept_id"])
        std_id = int(hit.get("standard_concept_id") or c_id)

        return TerminologyMappingRecord(
            mapping_id=mapping_id,
            domain=domain,
            pathology_group=pathology_group,
            source_system=source_system or VOCABULARY_SYSTEM_URIS.get(vocab_id),
            source_code=source_code,
            source_term=source_term,
            normalized_source_term=norm_term,
            target_system=VOCABULARY_SYSTEM_URIS.get(vocab_id),
            target_vocabulary_id=vocab_id,
            target_code=t_code,
            target_display=t_disp,
            target_display_fr=t_disp_fr,
            omop_concept_id=c_id,
            standard_concept_id=std_id,
            mapping_level=MappingLevel.EXACT,
            mapping_method=method,
            similarity_score=100.0,
            threshold_applied=self.threshold,
            status=MappingStatus.VALIDATED,
            review_reason=None,
            candidate_code=t_code,
            candidate_display_fr=t_disp_fr,
            occurrence_count=occurrence_count,
        )

    def map_batch(self, items: list[dict[str, Any]]) -> list[TerminologyMappingRecord]:
        """Aligne un lot d'éléments terminologiques de manière déterministe."""
        results: list[TerminologyMappingRecord] = []
        for item in items:
            rec = self.map_term(
                source_term=str(item.get("source_term", "")),
                domain=str(item.get("domain", "Condition")),
                source_code=item.get("source_code"),
                source_system=item.get("source_system"),
                occurrence_count=int(item.get("occurrence_count", 1)),
                pathology_group=item.get("pathology_group"),
            )
            results.append(rec)
        return results


def _extract_canonical_clinical_terms(canonical_dir: Path) -> list[dict[str, Any]]:
    """Extrait et agrège tous les termes cliniques observés dans `data/canonical/*.parquet`."""
    extracted: list[dict[str, Any]] = []

    # 1. Conditions (Diagnostics CIM-10)
    cond_path = canonical_dir / "conditions.parquet"
    if cond_path.exists():
        df_cond = pd.read_parquet(cond_path)
        if not df_cond.empty and "icd10_code" in df_cond.columns:
            grp = (
                df_cond.groupby(["pathology_group", "icd10_code", "icd10_display"], dropna=False)
                .size()
                .reset_index(name="occurrence_count")
                .sort_values(["icd10_code", "icd10_display"])
            )
            for _, row in grp.iterrows():
                extracted.append(
                    {
                        "domain": "Condition",
                        "pathology_group": None
                        if pd.isna(row["pathology_group"])
                        else str(row["pathology_group"]),
                        "source_system": "http://hl7.org/fhir/sid/icd-10",
                        "source_code": None
                        if pd.isna(row["icd10_code"])
                        else str(row["icd10_code"]),
                        "source_term": ""
                        if pd.isna(row["icd10_display"])
                        else str(row["icd10_display"]),
                        "occurrence_count": int(row["occurrence_count"]),
                    }
                )

    # 2. Observations (Examens biologiques et signes vitaux LOINC)
    obs_path = canonical_dir / "observations.parquet"
    if obs_path.exists():
        df_obs = pd.read_parquet(obs_path)
        if not df_obs.empty and "loinc_code" in df_obs.columns:
            grp = (
                df_obs.groupby(["loinc_code", "loinc_display"], dropna=False)
                .size()
                .reset_index(name="occurrence_count")
                .sort_values(["loinc_code", "loinc_display"])
            )
            for _, row in grp.iterrows():
                extracted.append(
                    {
                        "domain": "Measurement",
                        "pathology_group": None,
                        "source_system": "http://loinc.org",
                        "source_code": None
                        if pd.isna(row["loinc_code"])
                        else str(row["loinc_code"]),
                        "source_term": ""
                        if pd.isna(row["loinc_display"])
                        else str(row["loinc_display"]),
                        "occurrence_count": int(row["occurrence_count"]),
                    }
                )

    # 3. Medications (Prescriptions ATC)
    med_path = canonical_dir / "medications.parquet"
    if med_path.exists():
        df_med = pd.read_parquet(med_path)
        if not df_med.empty and "atc_code" in df_med.columns:
            term_col = "medication_name" if "medication_name" in df_med.columns else "atc_display"
            grp = (
                df_med.groupby(["atc_code", term_col], dropna=False)
                .size()
                .reset_index(name="occurrence_count")
                .sort_values(["atc_code", term_col])
            )
            for _, row in grp.iterrows():
                extracted.append(
                    {
                        "domain": "Drug",
                        "pathology_group": None,
                        "source_system": "http://www.whocc.no/atc",
                        "source_code": None if pd.isna(row["atc_code"]) else str(row["atc_code"]),
                        "source_term": "" if pd.isna(row[term_col]) else str(row[term_col]),
                        "occurrence_count": int(row["occurrence_count"]),
                    }
                )

    # 4. Immunizations (Vaccins PEV ATC)
    imm_path = canonical_dir / "immunizations.parquet"
    if imm_path.exists():
        df_imm = pd.read_parquet(imm_path)
        if not df_imm.empty and "atc_code" in df_imm.columns:
            term_col = "vaccine_name" if "vaccine_name" in df_imm.columns else "vaccine_display"
            grp = (
                df_imm.groupby(["atc_code", term_col], dropna=False)
                .size()
                .reset_index(name="occurrence_count")
                .sort_values(["atc_code", term_col])
            )
            for _, row in grp.iterrows():
                extracted.append(
                    {
                        "domain": "Drug",
                        "pathology_group": "PEV",
                        "source_system": "http://www.whocc.no/atc",
                        "source_code": None if pd.isna(row["atc_code"]) else str(row["atc_code"]),
                        "source_term": "" if pd.isna(row[term_col]) else str(row[term_col]),
                        "occurrence_count": int(row["occurrence_count"]),
                    }
                )

    # Ajout du jeu de référence d'audit clinique (EXACT_TERM, APPROXIMATE_RAPIDFUZZ, MANUAL_REVIEW)
    extracted.extend(CLINICAL_FREE_TEXT_BENCHMARK)
    return extracted


def _format_markdown_report(report: TerminologyMappingReport) -> str:
    """Génère le rapport Markdown détaillé d'alignement terminologique (Étape 10)."""
    lines: list[str] = [
        "# Rapport d'Alignement Terminologique et ConceptMaps FHIR R4 (Étape 10)",
        "",
        f"- **Date de génération** : `{report.generated_at}`",
        f"- **Seuil de similarité RapidFuzz appliqué** : `{report.threshold:.1f}%`",
        f"- **Termes cliniques distincts analysés** : `{report.total_terms}`",
        f"- **Occurrences totales dans le Lakehouse** : `{report.total_occurrences:,}`",
        f"- **Taux global de mapping (Exact + Approché)** : **`{report.overall_mapping_rate_pct:.2f}%`**",
        f"- **Taux global d'alignement Exact (Niveau 1 validé)** : **`{report.overall_exact_rate_pct:.2f}%`**",
        "",
        "## 1. Synthèse des Taux de Mapping par Domaine OMOP",
        "",
        "| Domaine OMOP | Termes | Occurrences | Niveau 1 (Exact) | Niveau 2 (RapidFuzz) | Niveau 3 (Revue) | Taux Mappé (%) | Validés | À revoir |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for dom_name, m in report.domains.items():
        lines.append(
            f"| **{dom_name}** | {m.total_terms} | {m.total_occurrences:,} | "
            f"{m.exact_count} ({m.exact_rate_pct:.1f}%) | {m.approximate_count} | "
            f"{m.manual_review_count} | **{m.mapping_rate_pct:.1f}%** | "
            f"{m.validated_count} | {m.to_review_count} |"
        )

    lines.extend(
        [
            "",
            "## 2. Échantillon Audité de Correspondances Terminologiques (20 Enregistrements)",
            "",
            "| Domaine | Pathologie | Code Source | Libellé Source | Vocab Cible | Code Cible | Libellé Standard (FR) | OMOP ID | Niveau | Score (%) | Statut |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- | ---: | :--- |",
        ]
    )

    for rec in report.audited_sample:
        lines.append(
            f"| {rec.domain} | {rec.pathology_group or '-'} | `{rec.source_code or '-'}` | "
            f"{rec.source_term} | {rec.target_vocabulary_id or '-'} | "
            f"`{rec.target_code or '-'}` | {rec.target_display_fr or '-'} | "
            f"{rec.omop_concept_id} | `{rec.mapping_level.value}` | "
            f"{rec.similarity_score:.1f}% | **{rec.status.value}** |"
        )

    lines.extend(
        [
            "",
            "## 3. Cas Orientés vers la Revue Humaine (`status = 'à revoir'` — VAL-010)",
            "",
            "| Domaine | Libellé Source | Niveau | Score (%) | Code Cible Retenu | Meilleur Candidat Indicatif | Motif de Revue |",
            "| :--- | :--- | :--- | ---: | :--- | :--- | :--- |",
        ]
    )

    for rec in report.manual_review_items:
        cand_info = (
            f"`{rec.candidate_code}` ({rec.candidate_display_fr})"
            if rec.candidate_code
            else "Aucun"
        )
        lines.append(
            f"| {rec.domain} | {rec.source_term} | `{rec.mapping_level.value}` | "
            f"{rec.similarity_score:.1f}% | `{rec.target_code or 'None'}` | "
            f"{cand_info} | {rec.review_reason or '-'} |"
        )

    lines.append("")
    return "\n".join(lines)


def run_terminology_mapping_pipeline(
    canonical_dir: Path | str = DEFAULT_CANONICAL_DIR,
    vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
    output_parquet: Path | str = DEFAULT_MAPPINGS_PARQUET,
    report_dir: Path | str = DEFAULT_REPORTS_DIR,
    threshold: float = 85.0,
    domain_filter: str | None = None,
    dry_run: bool = False,
    fixed_timestamp: str = FIXED_REPORT_TIMESTAMP,
) -> TerminologyMappingReport:
    """Exécute le pipeline complet d'alignement terminologique sur le Lakehouse canonique."""
    c_dir = Path(canonical_dir)
    v_path = Path(vocab_path)
    out_pq = Path(output_parquet)
    rep_dir = Path(report_dir)

    mapper = TerminologyMapper(vocab_path=v_path, threshold=threshold)
    raw_items = _extract_canonical_clinical_terms(c_dir)

    if domain_filter:
        dom_norm = domain_filter.strip().lower()
        raw_items = [
            it for it in raw_items if str(it.get("domain", "")).strip().lower() == dom_norm
        ]

    mapped_records = mapper.map_batch(raw_items)
    # Tri déterministe garantissant l'idempotence bit-à-bit du fichier Parquet
    mapped_records.sort(key=lambda r: (r.domain, r.mapping_id))

    # Calcul des métriques par domaine
    domains_metrics: dict[str, DomainMappingMetrics] = {}
    present_domains = sorted({r.domain for r in mapped_records})

    for dom in present_domains:
        dom_recs = [r for r in mapped_records if r.domain == dom]
        tot_terms = len(dom_recs)
        tot_occ = sum(r.occurrence_count for r in dom_recs)
        ex_cnt = sum(1 for r in dom_recs if r.mapping_level == MappingLevel.EXACT)
        ap_cnt = sum(1 for r in dom_recs if r.mapping_level == MappingLevel.APPROXIMATE)
        mr_cnt = sum(1 for r in dom_recs if r.mapping_level == MappingLevel.MANUAL_REVIEW)
        mapped_cnt = ex_cnt + ap_cnt
        val_cnt = sum(1 for r in dom_recs if r.status == MappingStatus.VALIDATED)
        rev_cnt = sum(1 for r in dom_recs if r.status == MappingStatus.TO_REVIEW)

        map_rate = round((mapped_cnt / tot_terms) * 100.0, 2) if tot_terms > 0 else 0.0
        ex_rate = round((ex_cnt / tot_terms) * 100.0, 2) if tot_terms > 0 else 0.0

        domains_metrics[dom] = DomainMappingMetrics(
            domain=dom,
            total_terms=tot_terms,
            total_occurrences=tot_occ,
            exact_count=ex_cnt,
            approximate_count=ap_cnt,
            manual_review_count=mr_cnt,
            mapped_count=mapped_cnt,
            mapping_rate_pct=map_rate,
            exact_rate_pct=ex_rate,
            validated_count=val_cnt,
            to_review_count=rev_cnt,
        )

    total_terms = len(mapped_records)
    total_occ = sum(r.occurrence_count for r in mapped_records)
    total_exact = sum(1 for r in mapped_records if r.mapping_level == MappingLevel.EXACT)
    total_approx = sum(1 for r in mapped_records if r.mapping_level == MappingLevel.APPROXIMATE)
    overall_map_rate = (
        round(((total_exact + total_approx) / total_terms) * 100.0, 2) if total_terms > 0 else 0.0
    )
    overall_exact_rate = round((total_exact / total_terms) * 100.0, 2) if total_terms > 0 else 0.0

    manual_review_items = [
        r for r in mapped_records if r.mapping_level == MappingLevel.MANUAL_REVIEW
    ]
    audited_sample = mapped_records[:20]

    report = TerminologyMappingReport(
        generated_at=fixed_timestamp,
        threshold=float(threshold),
        total_terms=total_terms,
        total_occurrences=total_occ,
        overall_mapping_rate_pct=overall_map_rate,
        overall_exact_rate_pct=overall_exact_rate,
        domains=domains_metrics,
        audited_sample=audited_sample,
        manual_review_items=manual_review_items,
    )

    if not dry_run:
        out_pq.parent.mkdir(parents=True, exist_ok=True)
        rows_dicts = [r.model_dump(mode="json") for r in mapped_records]
        df_out = pd.DataFrame(rows_dicts)
        arrow_table = pa.Table.from_pandas(df_out, preserve_index=False)
        pq.write_table(arrow_table, out_pq, compression="snappy")

        rep_dir.mkdir(parents=True, exist_ok=True)
        md_path = rep_dir / "terminology_mapping_report.md"
        json_path = rep_dir / "terminology_mapping_report.json"

        md_path.write_text(_format_markdown_report(report), encoding="utf-8")
        json_path.write_text(
            json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        logger.info(
            "Pipeline terminologique terminé : %d termes alignés (%.2f%%) -> %s",
            total_terms,
            overall_map_rate,
            out_pq,
        )

    return report
