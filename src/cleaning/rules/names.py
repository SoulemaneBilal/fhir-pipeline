"""Règles de normalisation des patronymes, réparations Mojibake et désinversion de noms.

Conforme à la spécification technique Étape 7 :
- Normalisation Unicode NFC, suppression des espaces superflus et casse (Titlecase/Uppercase)
- Restauration des corruptions d'encodage Mojibake (UTF-8 lu en Latin-1 / Windows-1252)
- Réparation des inversions de saisie et préfixes redondants prénom/nom (ex. Dzifa Sanvee -> Sanvee)
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

import pandas as pd

from src.cleaning.schemas import RuleResult

logger = logging.getLogger(__name__)

RULE_ID_NAME_NORM = "RULE-NAME-001"
RULE_ID_NAME_INVERSION = "RULE-NAME-002"
RULE_ID_MOJIBAKE = "RULE-ENCO-001"

# Table de correspondance systématique pour Mojibake UTF-8 -> Latin-1
MOJIBAKE_MAP: dict[str, str] = {
    "Ã©": "é",
    "Ã¨": "è",
    "Ã´": "ô",
    "Ã ": "à",
    "Ãª": "ê",
    "Ã®": "î",
    "Ã»": "û",
    "Ã§": "ç",
    "Ã‰": "É",
    "Ãˆ": "È",
    "Ã«": "ë",
    "Ã¯": "ï",
    "Ã¹": "ù",
    "Ã¢": "â",
    "Â ": " ",
    "Â": "",
}

RE_MOJIBAKE_PATTERN = re.compile(r"Ã[©ô¨»à§êîûÃ‰ˆ«ï¹¢®\s]|Ã[\x80-\xbf]|Â[^\s]|Â", re.UNICODE)


def repair_mojibake(val: Any) -> RuleResult:
    """Répare les corruptions d'encodage Mojibake UTF-8/Latin-1."""
    if val is None or pd.isna(val):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_MOJIBAKE,
            original_value=val,
        )

    val_str = str(val)
    if not val_str or not RE_MOJIBAKE_PATTERN.search(val_str):
        return RuleResult(
            cleaned_value=val_str,
            is_modified=False,
            rule_id=RULE_ID_MOJIBAKE,
            original_value=val,
        )

    # 1. Tentative de décodage binaire strict
    cleaned = val_str
    try:
        candidate = val_str.encode("latin-1").decode("utf-8")
        if not RE_MOJIBAKE_PATTERN.search(candidate):
            cleaned = candidate
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass

    # 2. Remplacement déterministe par dictionnaire si résidus
    if RE_MOJIBAKE_PATTERN.search(cleaned):
        for moj, fix in MOJIBAKE_MAP.items():
            if moj in cleaned:
                cleaned = cleaned.replace(moj, fix)

    is_modified = cleaned != val_str
    return RuleResult(
        cleaned_value=cleaned,
        is_modified=is_modified,
        rule_id=RULE_ID_MOJIBAKE,
        original_value=val,
        metadata={"repaired": is_modified},
    )


def _format_token_casing(token: str) -> str:
    """Capitalise un mot en tenant compte des tirets et apostrophes (ex. d'Almeida, Agoè-Nyivé)."""
    if not token:
        return ""

    # Gestion des particules d'Almeida, l'Espérance
    m_particle = re.match(r"^([dDlL]['’])(.*)$", token)
    if m_particle:
        part, rest = m_particle.group(1), m_particle.group(2)
        return part.lower() + (rest[0].upper() + rest[1:].lower() if rest else "")

    # Gestion des traits d'union
    if "-" in token:
        sub_parts = token.split("-")
        return "-".join((sp[0].upper() + sp[1:].lower() if sp else "") for sp in sub_parts)

    # Casing standard
    return token[0].upper() + token[1:].lower()


def normalize_name(val: Any, uppercase: bool = False) -> RuleResult:
    """Normalise un patronyme ou prénom togolais (Unicode NFC, suppression d'espaces, casse)."""
    if val is None or pd.isna(val):
        return RuleResult(
            cleaned_value=None,
            is_modified=False,
            rule_id=RULE_ID_NAME_NORM,
            original_value=val,
        )

    val_str = str(val)
    if not val_str.strip():
        return RuleResult(
            cleaned_value="",
            is_modified=val_str != "",
            rule_id=RULE_ID_NAME_NORM,
            original_value=val,
        )

    # 1. Normalisation Unicode NFC
    nfc_text = unicodedata.normalize("NFC", val_str)

    # 2. Réduction des espaces superflus
    trimmed = re.sub(r"\s+", " ", nfc_text).strip()

    # 3. Application de la casse
    if uppercase:
        formatted = trimmed.upper()
    else:
        tokens = trimmed.split(" ")
        formatted = " ".join(_format_token_casing(t) for t in tokens)

    is_modified = formatted != val_str
    return RuleResult(
        cleaned_value=formatted,
        is_modified=is_modified,
        rule_id=RULE_ID_NAME_NORM,
        original_value=val,
        metadata={"uppercase": uppercase},
    )


def repair_name_inversion(
    family_name: Any,
    given_name: Any,
) -> tuple[RuleResult, RuleResult]:
    """Répare la duplication ou préfixation du prénom dans le nom de famille.

    Exemple : given_name='Dzifa', family_name='Dzifa Sanvee' -> family_name='Sanvee'.
    """
    fam_str = (
        str(family_name).strip() if family_name is not None and not pd.isna(family_name) else ""
    )
    giv_str = str(given_name).strip() if given_name is not None and not pd.isna(given_name) else ""

    if not fam_str or not giv_str:
        return (
            RuleResult(
                cleaned_value=family_name,
                is_modified=False,
                rule_id=RULE_ID_NAME_INVERSION,
                original_value=family_name,
            ),
            RuleResult(
                cleaned_value=given_name,
                is_modified=False,
                rule_id=RULE_ID_NAME_INVERSION,
                original_value=given_name,
            ),
        )

    cleaned_fam = fam_str
    cleaned_giv = giv_str
    fam_modified = False
    giv_modified = False

    # 1. Le nom commence par le prénom + espace (ex: "Dzifa Sanvee", "Dzifa")
    prefix = f"{giv_str} "
    if cleaned_fam.lower().startswith(prefix.lower()):
        cleaned_fam = cleaned_fam[len(prefix) :].strip()
        fam_modified = True

    # 2. Le nom se termine par espace + prénom (ex: "Sanvee Dzifa", "Dzifa")
    suffix = f" {giv_str}"
    if cleaned_fam.lower().endswith(suffix.lower()):
        cleaned_fam = cleaned_fam[: -len(suffix)].strip()
        fam_modified = True

    # 3. Réciproquement, si le prénom contient le nom de famille par erreur
    fam_prefix = f"{cleaned_fam} "
    if cleaned_giv.lower().startswith(fam_prefix.lower()) and len(cleaned_giv) > len(fam_prefix):
        cleaned_giv = cleaned_giv[len(fam_prefix) :].strip()
        giv_modified = True

    fam_suffix = f" {cleaned_fam}"
    if cleaned_giv.lower().endswith(fam_suffix.lower()) and len(cleaned_giv) > len(fam_suffix):
        cleaned_giv = cleaned_giv[: -len(fam_suffix)].strip()
        giv_modified = True

    res_fam = RuleResult(
        cleaned_value=cleaned_fam if fam_modified else family_name,
        is_modified=fam_modified,
        rule_id=RULE_ID_NAME_INVERSION,
        original_value=family_name,
        metadata={"original_family_name": family_name} if fam_modified else {},
    )
    res_giv = RuleResult(
        cleaned_value=cleaned_giv if giv_modified else given_name,
        is_modified=giv_modified,
        rule_id=RULE_ID_NAME_INVERSION,
        original_value=given_name,
        metadata={"original_given_name": given_name} if giv_modified else {},
    )

    return res_fam, res_giv
