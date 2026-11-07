"""Règles de normalisation des dates et conversion des âges approximatifs.

Conforme à la spécification technique Étape 7 et à la décision clinique VAL-003 :
- Multi-formats composites (slash, tiret, point, compact) vers ISO 8601 YYYY-MM-DD
- Pivot 2 chiffres : <= 25 -> 20YY, > 25 -> 19YY
- Déduction d'âge approximatif (environ X ans, né vers YYYY) vers le 1er juillet (YYYY-07-01)
  avec marquage 'estimated_age_flag = True' et 'age_precision = "approximate-year"'.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any

import pandas as pd

from src.cleaning.schemas import RuleResult

logger = logging.getLogger(__name__)

RULE_ID_DATE = "RULE-DATE-001"
RULE_ID_APPROX_AGE = "RULE-DATE-002"

# Regex pour détection des formats non ISO
RE_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
RE_SLASH_4 = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
RE_DASH_4 = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{4})$")
RE_SLASH_INV = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")
RE_DOT_4 = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
RE_DOT_2 = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{2})$")
RE_SLASH_2 = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2})$")
RE_DASH_2 = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{2})$")
RE_COMPACT_8 = re.compile(r"^(\d{2})(\d{2})(\d{4})$")

# Regex pour approximations d'âge et années de naissance estimées
RE_APPROX_YEAR = re.compile(
    r"(?:né\s+vers|vers\s+l'an(?:née)?|vers\s+)\s*(\d{4})\b",
    re.IGNORECASE,
)
RE_APPROX_AGE = re.compile(
    r"(?:environ|env\.?|vers|~)\s*(\d{1,3})\s*(?:ans?)\b|"
    r"\b(\d{1,3})\s*(?:ans?)\s*(?:environ|env\.?|vers|~)?\b|"
    r"(?:environ|env\.?|vers|~)\s*(\d{1,3})\b",
    re.IGNORECASE,
)


def _pivot_two_digit_year(yy: int, pivot: int = 25) -> int:
    """Applique la règle de pivot sur 2 chiffres : <= 25 -> 20YY, > 25 -> 19YY."""
    if yy <= pivot:
        return 2000 + yy
    return 1900 + yy


def parse_approximate_age(val: Any, ref_year: int = 2024) -> dict[str, Any] | None:
    """Extrait l'âge approximatif et déduit la date de naissance au 01/07 (VAL-003).

    Retourne un dictionnaire contenant :
    - birth_date: date ISO estimée (YYYY-07-01)
    - is_estimated_birth_date: True
    - estimated_age_flag: True
    - age_precision: "approximate-year"
    - derived_age: âge calculé ou déduit
    - derived_year: année de naissance déduite
    """
    if val is None or pd.isna(val):
        return None

    val_str = str(val).strip()
    if not val_str:
        return None

    # 1. Vérification d'année explicite : 'né vers 2022'
    match_year = RE_APPROX_YEAR.search(val_str)
    if match_year:
        year = int(match_year.group(1))
        if 1900 <= year <= ref_year + 1:
            age = max(0, ref_year - year)
            return {
                "birth_date": f"{year:04d}-07-01",
                "is_estimated_birth_date": True,
                "estimated_age_flag": True,
                "age_precision": "approximate-year",
                "derived_age": age,
                "derived_year": year,
            }

    # 2. Vérification d'âge textuel : 'environ 10 ans', '~ 68 ans', 'vers 49 ans'
    match_age = RE_APPROX_AGE.search(val_str)
    if match_age:
        age_str = match_age.group(1) or match_age.group(2) or match_age.group(3)
        if age_str is not None:
            age = int(age_str)
            if 0 <= age <= 125:
                derived_year = ref_year - age
                return {
                    "birth_date": f"{derived_year:04d}-07-01",
                    "is_estimated_birth_date": True,
                    "estimated_age_flag": True,
                    "age_precision": "approximate-year",
                    "derived_age": age,
                    "derived_year": derived_year,
                }

    return None


def normalize_approximate_age(val: Any, ref_year: int = 2024) -> RuleResult:
    """Normalise un libellé d'âge approximatif en date de naissance estimée (VAL-003)."""
    parsed = parse_approximate_age(val, ref_year=ref_year)
    if parsed is not None:
        return RuleResult(
            cleaned_value=parsed["birth_date"],
            is_modified=True,
            rule_id=RULE_ID_APPROX_AGE,
            original_value=val,
            metadata=parsed,
        )

    return RuleResult(
        cleaned_value=val,
        is_modified=False,
        rule_id=RULE_ID_APPROX_AGE,
        original_value=val,
        metadata={"review_status": "not_approximate_age"},
    )


def normalize_date(
    val: Any,
    ref_year: int = 2024,
    pivot_year: int = 25,
    raise_on_error: bool = False,
) -> RuleResult:
    """Normalise une date multi-formats vers la chaîne canonique ISO 8601 (YYYY-MM-DD).

    Supporte : ISO (YYYY-MM-DD), JJ/MM/AAAA, JJ-MM-AAAA, AAAA/MM/JJ, JJ.MM.AAAA,
    JJ.MM.AA, JJ/MM/AA, JJMMAAAA.
    """
    _ = ref_year
    if val is None or pd.isna(val):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_DATE,
            original_value=val,
        )

    # Conversion des types datetime ou date natifs
    if isinstance(val, (date, datetime, pd.Timestamp)):
        iso_str = val.strftime("%Y-%m-%d")
        return RuleResult(
            cleaned_value=iso_str,
            is_modified=not isinstance(val, str),
            rule_id=RULE_ID_DATE,
            original_value=val,
        )

    val_str = str(val).strip()
    if not val_str:
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_DATE,
            original_value=val,
        )

    # Cas 1 : Déjà ISO 8601 strict (YYYY-MM-DD)
    m_iso = RE_ISO.match(val_str)
    if m_iso:
        y, m, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        try:
            date(y, m, d)
            return RuleResult(
                cleaned_value=val_str,
                is_modified=False,
                rule_id=RULE_ID_DATE,
                original_value=val,
            )
        except ValueError as err:
            if raise_on_error:
                raise ValueError(f"Date ISO calendairement invalide : {val_str}") from err
            return RuleResult(
                cleaned_value=val_str,
                is_modified=False,
                rule_id=RULE_ID_DATE,
                original_value=val,
                metadata={"error": "ERR_DATE_MALFORMED", "detail": str(err)},
            )

    # Cas 2 : ISO avec horodatage (ex: YYYY-MM-DDTHH:MM:SS)
    if "T" in val_str or " " in val_str:
        prefix = val_str.replace("T", " ").split()[0]
        m_prefix = RE_ISO.match(prefix)
        if m_prefix:
            y, m, d = int(m_prefix.group(1)), int(m_prefix.group(2)), int(m_prefix.group(3))
            try:
                date(y, m, d)
                return RuleResult(
                    cleaned_value=prefix,
                    is_modified=True,
                    rule_id=RULE_ID_DATE,
                    original_value=val,
                )
            except ValueError:
                pass

    # Cas 3 : Formats avec séparateurs (slash, tiret, point, compact)
    candidates: list[tuple[re.Pattern[str], str]] = [
        (RE_SLASH_4, "DMY4"),
        (RE_DASH_4, "DMY4"),
        (RE_SLASH_INV, "YMD4"),
        (RE_DOT_4, "DMY4"),
        (RE_COMPACT_8, "DMY4"),
        (RE_DOT_2, "DMY2"),
        (RE_SLASH_2, "DMY2"),
        (RE_DASH_2, "DMY2"),
    ]

    for pattern, kind in candidates:
        match = pattern.match(val_str)
        if not match:
            continue

        if kind == "DMY4":
            day = int(match.group(1))
            month = int(match.group(2))
            year = int(match.group(3))
        elif kind == "YMD4":
            year = int(match.group(1))
            month = int(match.group(2))
            day = int(match.group(3))
        elif kind == "DMY2":
            day = int(match.group(1))
            month = int(match.group(2))
            yy = int(match.group(3))
            year = _pivot_two_digit_year(yy, pivot=pivot_year)
        else:
            continue

        try:
            valid_dt = date(year, month, day)
            cleaned_iso = valid_dt.strftime("%Y-%m-%d")
            return RuleResult(
                cleaned_value=cleaned_iso,
                is_modified=True,
                rule_id=RULE_ID_DATE,
                original_value=val,
                metadata={"parsed_format": kind, "resolved_year": year},
            )
        except ValueError as err:
            if raise_on_error:
                raise ValueError(f"Date composite calendairement invalide : {val_str}") from err
            return RuleResult(
                cleaned_value=val_str,
                is_modified=False,
                rule_id=RULE_ID_DATE,
                original_value=val,
                metadata={"error": "ERR_DATE_MALFORMED", "detail": str(err)},
            )

    # Format inconnu
    if raise_on_error:
        raise ValueError(f"Format de date non reconnu : {val_str}")

    return RuleResult(
        cleaned_value=val_str,
        is_modified=False,
        rule_id=RULE_ID_DATE,
        original_value=val,
        metadata={"error": "ERR_DATE_MALFORMED"},
    )


def clean_date(val: Any, ref_year: int = 2024, pivot_year: int = 25) -> RuleResult:
    """Nettoie une date en évaluant d'abord l'âge approximatif (VAL-003) puis le multi-format."""
    if val is None or pd.isna(val):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_DATE,
            original_value=val,
        )

    val_str = str(val).strip()
    if not val_str:
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_DATE,
            original_value=val,
        )

    # Vérifier d'abord si c'est un âge approximatif
    parsed_approx = parse_approximate_age(val_str, ref_year=ref_year)
    if parsed_approx is not None:
        return RuleResult(
            cleaned_value=parsed_approx["birth_date"],
            is_modified=True,
            rule_id=RULE_ID_APPROX_AGE,
            original_value=val,
            metadata=parsed_approx,
        )

    # Sinon parser comme une date standard multi-formats
    return normalize_date(val, ref_year=ref_year, pivot_year=pivot_year)
