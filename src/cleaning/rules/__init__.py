"""Modules de règles unitaires et indépendantes pour le moteur de nettoyage Silver.

Regroupe l'ensemble des modules spécialisés :
- dates : normalisation multi-formats et déduction d'âge approximatif (VAL-003)
- names : casse, NFC, mojibake et désinversion nom/prénom
- units : virgules décimales, standardisation UCUM, sécurité BP et glycémie (VAL-007)
- clinical : normalisation des libellés et expansion d'abréviations
- facilities : rapprochement flou géographique togolais (rapidfuzz)
- sentinels : détection et conversion des codes sentinelles hospitaliers
"""

from __future__ import annotations

from src.cleaning.rules.clinical import (
    CLINICAL_ABBREVIATIONS_MAP,
    RULE_ID_CLINICAL,
    normalize_clinical_label,
)
from src.cleaning.rules.dates import (
    RULE_ID_APPROX_AGE,
    RULE_ID_DATE,
    clean_date,
    normalize_approximate_age,
    normalize_date,
    parse_approximate_age,
)
from src.cleaning.rules.facilities import (
    DEFAULT_SIMILARITY_THRESHOLD,
    RULE_ID_FACILITY,
    FacilityMatcher,
    get_facility_matcher,
    match_facility,
)
from src.cleaning.rules.names import (
    RULE_ID_MOJIBAKE,
    RULE_ID_NAME_INVERSION,
    RULE_ID_NAME_NORM,
    normalize_name,
    repair_mojibake,
    repair_name_inversion,
)
from src.cleaning.rules.sentinels import (
    NUMERIC_SENTINELS,
    RULE_ID_SENTINEL,
    STRING_SENTINELS,
    clean_sentinel,
    is_sentinel,
)
from src.cleaning.rules.units import (
    LOINC_DEFAULT_UNITS,
    RULE_ID_COMMA,
    RULE_ID_UNIT,
    UCUM_UNIT_MAP,
    convert_glycemia,
    normalize_decimal_comma,
    normalize_unit,
)

__all__ = [
    "CLINICAL_ABBREVIATIONS_MAP",
    "DEFAULT_SIMILARITY_THRESHOLD",
    "LOINC_DEFAULT_UNITS",
    "NUMERIC_SENTINELS",
    "RULE_ID_APPROX_AGE",
    "RULE_ID_CLINICAL",
    "RULE_ID_COMMA",
    "RULE_ID_DATE",
    "RULE_ID_FACILITY",
    "RULE_ID_MOJIBAKE",
    "RULE_ID_NAME_INVERSION",
    "RULE_ID_NAME_NORM",
    "RULE_ID_SENTINEL",
    "RULE_ID_UNIT",
    "STRING_SENTINELS",
    "UCUM_UNIT_MAP",
    "clean_date",
    "clean_sentinel",
    "convert_glycemia",
    "FacilityMatcher",
    "get_facility_matcher",
    "is_sentinel",
    "match_facility",
    "normalize_approximate_age",
    "normalize_clinical_label",
    "normalize_date",
    "normalize_decimal_comma",
    "normalize_name",
    "normalize_unit",
    "parse_approximate_age",
    "repair_mojibake",
    "repair_name_inversion",
]
