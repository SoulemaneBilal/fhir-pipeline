"""Règles de conversion des codes sentinelles hospitaliers en valeurs manquantes.

Conforme à la spécification technique Étape 7 :
- Détection des codes sentinelles numériques (-1, 999, -999, 9999)
- Détection des sentinelles textuelles (NA, ND, N/A, INCONNU, ?, NULL, NONE, UNKNOWN, MISSING)
- Conversion explicite en None / pd.NA avec journalisation d'audit
"""

from __future__ import annotations

import logging
import math
from typing import Any

import pandas as pd

from src.cleaning.schemas import RuleResult

logger = logging.getLogger(__name__)

RULE_ID_SENTINEL = "RULE-SENT-001"

STRING_SENTINELS: frozenset[str] = frozenset(
    {
        "-1",
        "999",
        "-999",
        "9999",
        "NA",
        "ND",
        "N/A",
        "N / A",
        "N.A.",
        "N.D.",
        "INCONNU",
        "?",
        "NULL",
        "NONE",
        "UNKNOWN",
        "MISSING",
    }
)

NUMERIC_SENTINELS: frozenset[float] = frozenset({-1.0, 999.0, -999.0, 9999.0})


def is_sentinel(val: Any) -> bool:
    """Vérifie si une valeur donnée correspond à un code sentinelle hospitalier d'indétermination."""
    if val is None or pd.isna(val):
        return False

    if isinstance(val, (int, float)):
        if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
            return False
        return float(val) in NUMERIC_SENTINELS

    val_str = str(val).strip().upper()
    if val_str in STRING_SENTINELS:
        return True

    # Détection de chaîne représentant un float sentinelle (ex: '999.0', '-1.0')
    try:
        f_val = float(val_str)
        return f_val in NUMERIC_SENTINELS
    except ValueError:
        pass

    return False


def clean_sentinel(val: Any, use_pd_na: bool = False) -> RuleResult:
    """Convertit un code sentinelle hospitalier en valeur manquante explicite (None / pd.NA)."""
    if val is None or pd.isna(val):
        return RuleResult(
            cleaned_value=None if not use_pd_na else pd.NA,
            is_modified=False,
            rule_id=RULE_ID_SENTINEL,
            original_value=val,
        )

    if is_sentinel(val):
        replacement = pd.NA if use_pd_na else None
        return RuleResult(
            cleaned_value=replacement,
            is_modified=True,
            rule_id=RULE_ID_SENTINEL,
            original_value=val,
            metadata={"sentinel_detected": True, "raw_sentinel": str(val)},
        )

    return RuleResult(
        cleaned_value=val,
        is_modified=False,
        rule_id=RULE_ID_SENTINEL,
        original_value=val,
    )
