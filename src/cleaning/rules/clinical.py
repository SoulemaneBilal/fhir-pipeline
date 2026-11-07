"""Règles de normalisation des libellés cliniques et abréviations médicales françaises.

Conforme à la spécification technique Étape 7 :
- Suppression des suffixes d'artefacts '(forme libre)'
- Restauration des caractères diacritiques et Mojibake
- Expansion systématique des abréviations médicales usuelles vers les désignations canoniques :
  * palu simple, accès palustre, palu grave -> Paludisme
  * HTA stade 1, hta essentielle, crise de tension -> Hypertension artérielle
  * GEA fébrile, gastro aiguë, syndrome de diarrhée -> Gastro-entérite aiguë
  * IRA haute, IRA fébrile, infection respiratoire -> Infection respiratoire aiguë
  * Susp. TB, suspicion BK, TB pulmonaire -> Tuberculose
"""

from __future__ import annotations

import logging
import re
from typing import Any

import pandas as pd

from src.cleaning.rules.names import repair_mojibake
from src.cleaning.schemas import RuleResult

logger = logging.getLogger(__name__)

RULE_ID_CLINICAL = "RULE-CLIN-001"

# Regex pour éliminer les suffixes de texte libre
RE_FORME_LIBRE = re.compile(r"\s*\(\s*forme\s+libre\s*\)\s*$", re.IGNORECASE)

# Table de correspondance systématique pour l'expansion des abréviations médicales
CLINICAL_ABBREVIATIONS_MAP: dict[str, str] = {
    # Paludisme
    "palu simple": "Paludisme",
    "accès palustre": "Paludisme",
    "acces palustre": "Paludisme",
    "palu grave": "Paludisme",
    "susp. palu": "Paludisme",
    "susp palu": "Paludisme",
    "palu": "Paludisme",
    # Hypertension artérielle
    "hta stade 1": "Hypertension artérielle",
    "hta essentielle": "Hypertension artérielle",
    "tension artérielle": "Hypertension artérielle",
    "tension arterielle": "Hypertension artérielle",
    "crise de tension": "Hypertension artérielle",
    "hta": "Hypertension artérielle",
    # Gastro-entérite aiguë
    "gea fébrile": "Gastro-entérite aiguë",
    "gea febrile": "Gastro-entérite aiguë",
    "gastro aiguë": "Gastro-entérite aiguë",
    "gastro aigue": "Gastro-entérite aiguë",
    "syndrome de diarrhée": "Gastro-entérite aiguë",
    "syndrome de diarrhee": "Gastro-entérite aiguë",
    "diarrhée aiguë": "Gastro-entérite aiguë",
    "diarrhee aigue": "Gastro-entérite aiguë",
    "gea": "Gastro-entérite aiguë",
    # Infection respiratoire aiguë
    "ira haute": "Infection respiratoire aiguë",
    "ira fébrile": "Infection respiratoire aiguë",
    "ira febrile": "Infection respiratoire aiguë",
    "infection respiratoire": "Infection respiratoire aiguë",
    "bronchite aiguë": "Infection respiratoire aiguë",
    "bronchite aigue": "Infection respiratoire aiguë",
    "ira": "Infection respiratoire aiguë",
    # Tuberculose
    "susp. tb": "Tuberculose",
    "susp tb": "Tuberculose",
    "suspicion bk": "Tuberculose",
    "tb pulmonaire": "Tuberculose",
    "tb": "Tuberculose",
    "bk": "Tuberculose",
}


def normalize_clinical_label(text: Any) -> RuleResult:
    """Normalise une désignation clinique textuelle (diagnostic, motif d'admission, observation).

    Effectue :
    1. Suppression du suffixe '(forme libre)'
    2. Réparation d'encodage Mojibake
    3. Normalisation des espaces
    4. Expansion des abréviations médicales
    """
    if text is None or pd.isna(text):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_CLINICAL,
            original_value=text,
        )

    val_str = str(text)
    if not val_str.strip():
        return RuleResult(
            cleaned_value=val_str,
            is_modified=False,
            rule_id=RULE_ID_CLINICAL,
            original_value=text,
        )

    # 1. Suppression du suffixe '(forme libre)'
    cleaned = RE_FORME_LIBRE.sub("", val_str).strip()

    # 2. Réparation Mojibake
    mojibake_res = repair_mojibake(cleaned)
    if mojibake_res.is_modified and mojibake_res.cleaned_value:
        cleaned = str(mojibake_res.cleaned_value)

    # 3. Réduction des espaces superflus
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # 4. Expansion des abréviations médicales
    cleaned_lower = cleaned.lower()
    if cleaned_lower in CLINICAL_ABBREVIATIONS_MAP:
        expanded = CLINICAL_ABBREVIATIONS_MAP[cleaned_lower]
        return RuleResult(
            cleaned_value=expanded,
            is_modified=True,
            rule_id=RULE_ID_CLINICAL,
            original_value=text,
            metadata={"abbreviation_expanded": True, "canonical_concept": expanded},
        )

    is_modified = cleaned != val_str
    return RuleResult(
        cleaned_value=cleaned,
        is_modified=is_modified,
        rule_id=RULE_ID_CLINICAL,
        original_value=text,
        metadata={"suffix_stripped": is_modified},
    )
