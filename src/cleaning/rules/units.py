"""Règles de normalisation des unités cliniques (UCUM), séparateurs décimaux et VAL-007.

Conforme à la spécification technique Étape 7 et à la décision VAL-007 :
- Remplacement de la virgule décimale francophone par le point standard
- Standardisation des unités vers le système international UCUM (Cel, mm[Hg], g/L, etc.)
- Sécurité physiologique de magnitude sur la pression artérielle (cmHg vs mmHg)
- Conversion de glycémie standardisée selon VAL-007 (1 g/L = 5.551 mmol/L)
- Inférence des unités manquantes pour les observations quantitatives via le code LOINC
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any

import pandas as pd

from src.cleaning.schemas import RuleResult

logger = logging.getLogger(__name__)

RULE_ID_COMMA = "RULE-MEAS-001"
RULE_ID_UNIT = "RULE-MEAS-002"

RE_COMMA_FLOAT = re.compile(r"^\s*([-+]?\d+),(\d+)\s*$")

# Mapping unitaire direct vers les symboles stricts UCUM
UCUM_UNIT_MAP: dict[str, str] = {
    "°C": "Cel",
    "deg C": "Cel",
    "degC": "Cel",
    "C": "Cel",
    "mmHg": "mm[Hg]",
    "mmol/l": "mmol/L",
    "g/l": "g/L",
    "mg/l": "mg/L",
    "kilos": "kg",
    "KG": "kg",
    "kilo": "kg",
    "{breaths}/min_non_std": "{breaths}/min",
    "wk_non_std": "wk",
    "g/L_non_std": "g/L",
}

# Unités associées aux codes LOINC quantitatifs fréquents
LOINC_DEFAULT_UNITS: dict[str, str] = {
    "8310-5": "Cel",  # Température corporelle
    "8480-6": "mm[Hg]",  # Pression artérielle systolique (PAS)
    "8462-4": "mm[Hg]",  # Pression artérielle diastolique (PAD)
    "9279-1": "{breaths}/min",  # Fréquence respiratoire
    "8867-4": "/min",  # Fréquence cardiaque
    "29463-7": "kg",  # Poids corporel
    "8302-2": "cm",  # Taille / stature
    "1558-6": "g/L",  # Glycémie à jeun sérum/plasma
    "56072-2": "mm",  # Périmètre brachial (PB)
    "11884-4": "wk",  # Âge gestationnel
    "718-7": "g/dL",  # Hémoglobine
}

# Codes LOINC qualitatifs (ne doivent pas comporter d'unité de mesure)
LOINC_QUALITATIVE_CODES: frozenset[str] = frozenset(
    {
        "58900-2",  # TDR Paludisme
        "75622-1",  # Test rapide VIH 1 et 2
        "89371-9",  # GeneXpert MTB/RIF
    }
)


def normalize_decimal_comma(val: Any, as_float: bool = False) -> RuleResult:
    """Remplace la virgule décimale francophone par un point standard."""
    if val is None or pd.isna(val):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_COMMA,
            original_value=val,
        )

    if isinstance(val, (int, float)):
        if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
            return RuleResult(
                cleaned_value=None,
                is_modified=False,
                rule_id=RULE_ID_COMMA,
                original_value=val,
            )
        return RuleResult(
            cleaned_value=val,
            is_modified=False,
            rule_id=RULE_ID_COMMA,
            original_value=val,
        )

    val_str = str(val).strip()
    match = RE_COMMA_FLOAT.match(val_str)
    if match:
        dot_str = f"{match.group(1)}.{match.group(2)}"
        cleaned: str | float = float(dot_str) if as_float else dot_str
        return RuleResult(
            cleaned_value=cleaned,
            is_modified=True,
            rule_id=RULE_ID_COMMA,
            original_value=val,
            metadata={"converted_from_comma": True},
        )

    return RuleResult(
        cleaned_value=val,
        is_modified=False,
        rule_id=RULE_ID_COMMA,
        original_value=val,
    )


def normalize_unit(
    unit: Any,
    val_numeric: float | None = None,
    loinc_code: str | None = None,
) -> RuleResult:
    """Normalise une unité de mesure clinique selon le standard international UCUM.

    Prend en compte :
    - La table de correspondance UCUM (Cel, mm[Hg], g/L, etc.)
    - La détection de sécurité sur la magnitude cmHg vs mmHg
    - L'inférence d'unité par code LOINC pour mesures quantitatives
    - La suppression d'unités parasites ('nan_non_std') sur les tests qualitatifs
    """
    raw_unit = str(unit).strip() if unit is not None and not pd.isna(unit) else ""
    cleaned_unit = raw_unit
    is_modified = False
    metadata: dict[str, Any] = {}

    # 1. Gestion des observations qualitatives
    if loinc_code in LOINC_QUALITATIVE_CODES or raw_unit in ("nan_non_std", "nan", "None"):
        if raw_unit:
            return RuleResult(
                cleaned_value=None,
                is_modified=True,
                rule_id=RULE_ID_UNIT,
                original_value=unit,
                metadata={"reason": "qualitative_test_has_no_unit"},
            )
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_UNIT,
            original_value=unit,
        )

    # 2. Vérification de sécurité de magnitude sur la pression artérielle (cmHg)
    if raw_unit.lower() == "cmhg":
        cleaned_unit = "mm[Hg]"
        is_modified = True
        if val_numeric is not None and not pd.isna(val_numeric):
            num = float(val_numeric)
            if num >= 50.0:
                # La valeur numérique est déjà en mmHg (ex: 148 cmHg -> 148 mmHg)
                metadata["bp_safety"] = "relabel_only"
                metadata["converted_numeric"] = num
            elif num < 30.0:
                # Vraie mesure en cmHg (ex: 14.8 cmHg -> 148.0 mmHg)
                metadata["bp_safety"] = "multiplied_by_10"
                metadata["converted_numeric"] = round(num * 10.0, 2)
            else:
                metadata["bp_safety"] = "ambiguous_magnitude"
                metadata["converted_numeric"] = num
        return RuleResult(
            cleaned_value=cleaned_unit,
            is_modified=is_modified,
            rule_id=RULE_ID_UNIT,
            original_value=unit,
            metadata=metadata,
        )

    # 3. Correspondance directe par dictionnaire UCUM
    if raw_unit in UCUM_UNIT_MAP:
        cleaned_unit = UCUM_UNIT_MAP[raw_unit]
        is_modified = True
        return RuleResult(
            cleaned_value=cleaned_unit,
            is_modified=is_modified,
            rule_id=RULE_ID_UNIT,
            original_value=unit,
            metadata=metadata,
        )

    # 4. Inférence d'unité manquante via le code LOINC
    if not raw_unit and loinc_code and loinc_code in LOINC_DEFAULT_UNITS:
        cleaned_unit = LOINC_DEFAULT_UNITS[loinc_code]
        is_modified = True
        metadata["inferred_from_loinc"] = loinc_code
        return RuleResult(
            cleaned_value=cleaned_unit,
            is_modified=is_modified,
            rule_id=RULE_ID_UNIT,
            original_value=unit,
            metadata=metadata,
        )

    # 5. Déjà conforme ou inconnu
    return RuleResult(
        cleaned_value=raw_unit if raw_unit else None,
        is_modified=False,
        rule_id=RULE_ID_UNIT,
        original_value=unit,
        metadata=metadata,
    )


def convert_glycemia(
    val_numeric: float,
    from_unit: str,
    to_unit: str = "mmol/L",
) -> RuleResult:
    """Convertit une glycémie entre unités biologiques standard selon VAL-007.

    Facteurs : 1 g/L = 5.551 mmol/L ; 100 mg/dL = 1 g/L.
    """
    if val_numeric is None or pd.isna(val_numeric):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_UNIT,
            original_value=val_numeric,
        )

    num = float(val_numeric)
    f_unit = from_unit.strip().lower()
    t_unit = to_unit.strip().lower()

    if f_unit in ("g/l", "g/l_non_std") and t_unit == "mmol/l":
        converted = round(num * 5.551, 2)
        return RuleResult(
            cleaned_value=converted,
            is_modified=True,
            rule_id=RULE_ID_UNIT,
            original_value=val_numeric,
            metadata={"from_unit": from_unit, "to_unit": to_unit, "factor": 5.551},
        )

    if f_unit in ("mmol/l", "mmol/l_non_std") and t_unit == "g/l":
        converted = round(num / 5.551, 2)
        return RuleResult(
            cleaned_value=converted,
            is_modified=True,
            rule_id=RULE_ID_UNIT,
            original_value=val_numeric,
            metadata={"from_unit": from_unit, "to_unit": to_unit, "factor": 5.551},
        )

    if f_unit in ("mg/dl", "mg/l") and t_unit == "g/l":
        factor = 100.0 if f_unit == "mg/dl" else 1000.0
        converted = round(num / factor, 2)
        return RuleResult(
            cleaned_value=converted,
            is_modified=True,
            rule_id=RULE_ID_UNIT,
            original_value=val_numeric,
            metadata={"from_unit": from_unit, "to_unit": to_unit, "divisor": factor},
        )

    return RuleResult(
        cleaned_value=num,
        is_modified=False,
        rule_id=RULE_ID_UNIT,
        original_value=val_numeric,
        metadata={"note": "identical_or_unsupported_conversion"},
    )
