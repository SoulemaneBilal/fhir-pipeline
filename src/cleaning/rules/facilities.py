"""Règles de rapprochement flou et réconciliation des formations sanitaires togolaises.

Conforme à la spécification technique Étape 7 et au Principe #4 d'AGENT.md :
- Réconciliation avec le référentiel national togo_health_geography.parquet (185 structures)
- Nettoyage des préfixes et suffixes parasites ( (Annexe), Centre, CMS CMS)
- Similarité lexicale robuste via rapidfuzz (fuzz.token_sort_ratio, seuil 80.0%)
- En cas de score >= 80.0% : substitution par le nom officiel et enrichissement métadonnées
- En cas de score < 80.0% : marquage 'à revoir' sans altération silencieuse
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import pandas as pd
from rapidfuzz import fuzz, process

from src.cleaning.schemas import RuleResult

logger = logging.getLogger(__name__)

RULE_ID_FACILITY = "RULE-FACI-001"
DEFAULT_GEOGRAPHY_PATH = Path("data/reference/togo_health_geography.parquet")
DEFAULT_SIMILARITY_THRESHOLD = 80.0

RE_ANNEXE = re.compile(r"\s*\(\s*annexe\s*\)", re.IGNORECASE)
RE_DOUBLE_CMS = re.compile(r"^CMS\s+CMS\s+", re.IGNORECASE)
RE_DOUBLE_USP = re.compile(r"^USP\s+USP\s+", re.IGNORECASE)
RE_CENTRE_PREFIX = re.compile(
    r"^Centre\s+(Hôpital|Hopital|CMS|USP|CHR|CHU)\b",
    re.IGNORECASE,
)
RE_CHR_PREF = re.compile(r"\bCHR\s+Pr[ée]fectoral\b", re.IGNORECASE)


def clean_facility_query(raw_name: str) -> str:
    """Élimine le bruit typique des libellés informels togolais pour maximiser la similarité."""
    s = raw_name.strip()
    s = RE_ANNEXE.sub("", s)
    s = RE_DOUBLE_CMS.sub("CMS ", s)
    s = RE_DOUBLE_USP.sub("USP ", s)
    s = RE_CENTRE_PREFIX.sub(r"\1", s)
    s = RE_CHR_PREF.sub("Centre Hospitalier Préfectoral", s)
    return re.sub(r"\s+", " ", s).strip()


class FacilityMatcher:
    """Gestionnaire de réconciliation géographique des formations sanitaires du Togo."""

    def __init__(
        self,
        reference_path: Path | str | None = None,
        default_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> None:
        self.reference_path = Path(reference_path or DEFAULT_GEOGRAPHY_PATH)
        self.default_threshold = default_threshold
        self._df: pd.DataFrame | None = None
        self._names_list: list[str] = []
        self._load_reference()

    def _load_reference(self) -> None:
        """Charge le référentiel géographique depuis le fichier Parquet."""
        if not self.reference_path.exists():
            logger.warning("Référentiel géographique introuvable : %s", self.reference_path)
            return

        try:
            self._df = pd.read_parquet(self.reference_path)
            if "name" in self._df.columns:
                self._names_list = self._df["name"].tolist()
            logger.info(
                "Référentiel togolais chargé : %d formations sanitaires",
                len(self._names_list),
            )
        except Exception as e:
            logger.error("Erreur lors de la lecture du référentiel %s : %s", self.reference_path, e)

    @property
    def is_loaded(self) -> bool:
        """Indique si le référentiel a été chargé avec succès."""
        return self._df is not None and len(self._names_list) > 0

    def match(
        self,
        name: Any,
        threshold: float | None = None,
    ) -> RuleResult:
        """Rapproche un nom de formation sanitaire avec le référentiel officiel togolais."""
        if name is None or pd.isna(name):
            return RuleResult(
                cleaned_value=None,
                is_modified=False,
                rule_id=RULE_ID_FACILITY,
                original_value=name,
            )

        val_str = str(name).strip()
        if not val_str:
            return RuleResult(
                cleaned_value=name,
                is_modified=False,
                rule_id=RULE_ID_FACILITY,
                original_value=name,
            )

        if not self.is_loaded or self._df is None:
            return RuleResult(
                cleaned_value=val_str,
                is_modified=False,
                rule_id=RULE_ID_FACILITY,
                original_value=name,
                metadata={"error": "reference_geography_not_loaded"},
            )

        limit_score = threshold if threshold is not None else self.default_threshold
        query = clean_facility_query(val_str)

        # Rapprochement flou avec token_sort_ratio
        extract_result = process.extractOne(
            query,
            self._names_list,
            scorer=fuzz.token_sort_ratio,
        )

        if extract_result is None:
            return RuleResult(
                cleaned_value=val_str,
                is_modified=False,
                rule_id=RULE_ID_FACILITY,
                original_value=name,
                metadata={"review_status": "à revoir", "reason": "no_candidates"},
            )

        matched_name, score, idx = extract_result
        score_val = float(score)

        if score_val >= limit_score:
            # Succès : assignation des attributs officiels du référentiel
            row = self._df.iloc[idx]
            canonical_name = str(row["name"])
            is_modified = canonical_name != val_str

            metadata = {
                "score": score_val,
                "review_status": "matched",
                "facility_id": str(row["facility_id"]),
                "facility_code": str(row["facility_code"]),
                "category": str(row["category"]),
                "pyramid_level": int(row["pyramid_level"]),
                "district_code": str(row["district_code"]),
                "district_name": str(row["district_name"]),
                "region_code": str(row["region_code"]),
                "region_name": str(row["region_name"]),
            }
            return RuleResult(
                cleaned_value=canonical_name,
                is_modified=is_modified,
                rule_id=RULE_ID_FACILITY,
                original_value=name,
                metadata=metadata,
            )

        # Échec : sous le seuil -> Principe #4 Zéro supposition clinique silencieuse
        metadata = {
            "score": score_val,
            "review_status": "à revoir",
            "best_candidate": str(matched_name),
            "threshold": limit_score,
        }
        return RuleResult(
            cleaned_value=val_str,
            is_modified=False,
            rule_id=RULE_ID_FACILITY,
            original_value=name,
            metadata=metadata,
        )


_DEFAULT_MATCHER: FacilityMatcher | None = None


def get_facility_matcher(
    reference_path: Path | str | None = None,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> FacilityMatcher:
    """Fournit l'instance partagée du FacilityMatcher (singleton mis en cache)."""
    global _DEFAULT_MATCHER
    if _DEFAULT_MATCHER is None or reference_path is not None:
        matcher = FacilityMatcher(
            reference_path=reference_path,
            default_threshold=threshold,
        )
        if reference_path is None:
            _DEFAULT_MATCHER = matcher
        return matcher
    return _DEFAULT_MATCHER


def match_facility(
    name: Any,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    reference_path: Path | str | None = None,
) -> RuleResult:
    """Fonction utilitaire directe pour rapprocher un nom de formation sanitaire."""
    matcher = get_facility_matcher(reference_path=reference_path, threshold=threshold)
    return matcher.match(name, threshold=threshold)
