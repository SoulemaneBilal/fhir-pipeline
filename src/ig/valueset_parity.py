"""Vérification de parité des ValueSets FHIR entre `ig/fsh-generated/` et `terminology/valuesets/`.

🔒 **SOURCE DE VÉRITÉ** : Les fichiers dans `ig/fsh-generated/resources/ValueSet-*.json`
sont les définitions *source* du Guide d'Implémentation FHIR Togo, générées par SUSHI
à partir des sources FSH. Ils constituent la référence officielle (compose avec référence
au système CodeSystem, sans liste de codes explicites).

Les fichiers dans `terminology/valuesets/vs-togo-*.json` sont les *expansions* générées
par `src/terminology/fhir_exports.py`. Ils contiennent la liste complète des codes et
displays pour chaque système CodeSystem.

Ce module vérifie que :
1. Les mêmes 7 ValueSets existent dans les deux dossiers (parité de présence).
2. Les métadonnées clés (name, title, description, url, status, version) sont identiques.
3. Les codes listés dans les expansions `terminology/valuesets/` correspondent bien
   au système CodeSystem référencé par la définition `ig/fsh-generated/`.

Toute divergence est signalée comme une erreur de parité.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Dossiers de référence (chemins relatifs à la racine du projet)
IG_VALUESETS_DIR: Path = Path("ig/fsh-generated/resources")
TERMINOLOGY_VALUESETS_DIR: Path = Path("terminology/valuesets")

# Préfixe des fichiers ValueSets dans ig/fsh-generated/
IG_VALUESET_PREFIX: str = "ValueSet-"
# Liste attendue des ValueSets communs (basés sur le nom sans préfixe/extension)
EXPECTED_VALUESET_NAMES: list[str] = [
    "vs-togo-essential-medications-fr",
    "vs-togo-facility-categories-fr",
    "vs-togo-health-districts-fr",
    "vs-togo-health-regions-fr",
    "vs-togo-pev-vaccines-fr",
    "vs-togo-priority-conditions-fr",
    "vs-togo-procedures-fr",
    "vs-togo-vital-signs-lab-fr",
]

# Métadonnées qui doivent être identiques entre les deux définitions
CORE_METADATA_FIELDS: list[str] = [
    "name",
    "title",
    "description",
    "url",
    "status",
    "version",
]


class ValueSetParityError(Exception):
    """Erreur de parité entre deux définitions de ValueSet."""


def _load_json(path: Path) -> dict[str, Any]:
    """Charge un fichier JSON."""
    return json.loads(path.read_text(encoding="utf-8"))


def _ig_valueset_path(vs_name: str) -> Path:
    """Retourne le chemin du ValueSet dans ig/fsh-generated/."""
    return IG_VALUESETS_DIR / f"{IG_VALUESET_PREFIX}{vs_name}.json"


def _terminology_valueset_path(vs_name: str) -> Path:
    """Retourne le chemin du ValueSet dans terminology/valuesets/."""
    return TERMINOLOGY_VALUESETS_DIR / f"{vs_name}.json"


def check_valueset_presence() -> list[str]:
    """Vérifie que les mêmes 7 ValueSets existent dans les deux dossiers.

    Returns:
        Liste des messages d'erreur (vide si tout est conforme).
    """
    errors: list[str] = []

    ig_files = {
        p.name.replace(IG_VALUESET_PREFIX, "").replace(".json", "")
        for p in IG_VALUESETS_DIR.glob(f"{IG_VALUESET_PREFIX}*.json")
        if p.name.replace(IG_VALUESET_PREFIX, "").replace(".json", "") in EXPECTED_VALUESET_NAMES
    }
    term_files = {
        p.name.replace(".json", "")
        for p in TERMINOLOGY_VALUESETS_DIR.glob("vs-togo-*.json")
        if p.name.replace(".json", "") in EXPECTED_VALUESET_NAMES
    }

    expected_set = set(EXPECTED_VALUESET_NAMES)

    missing_in_ig = sorted(expected_set - ig_files)
    missing_in_term = sorted(expected_set - term_files)
    extra_in_ig = sorted(ig_files - expected_set)
    extra_in_term = sorted(term_files - expected_set)

    if missing_in_ig:
        errors.append(f"ValueSets manquants dans ig/fsh-generated/ : {', '.join(missing_in_ig)}")
    if missing_in_term:
        errors.append(
            f"ValueSets manquants dans terminology/valuesets/ : {', '.join(missing_in_term)}"
        )
    if extra_in_ig:
        errors.append(f"ValueSets inattendus dans ig/fsh-generated/ : {', '.join(extra_in_ig)}")
    if extra_in_term:
        errors.append(
            f"ValueSets inattendus dans terminology/valuesets/ : {', '.join(extra_in_term)}"
        )

    return errors


def check_valueset_metadata(vs_name: str) -> list[str]:
    """Vérifie que les métadonnées clés sont identiques entre les deux définitions.

    Args:
        vs_name: Nom du ValueSet (ex. vs-togo-health-regions-fr).

    Returns:
        Liste des messages d'erreur (vide si tout est conforme).
    """
    errors: list[str] = []

    ig_path = _ig_valueset_path(vs_name)
    term_path = _terminology_valueset_path(vs_name)

    if not ig_path.exists():
        return [f"Fichier ig/fsh-generated/ introuvable : {ig_path.name}"]
    if not term_path.exists():
        return [f"Fichier terminology/valuesets/ introuvable : {term_path.name}"]

    ig_vs = _load_json(ig_path)
    term_vs = _load_json(term_path)

    for field in CORE_METADATA_FIELDS:
        ig_val = ig_vs.get(field)
        term_val = term_vs.get(field)
        if ig_val != term_val:
            errors.append(
                f"{vs_name} : champ '{field}' divergent "
                f"(ig/fsh-generated/={ig_val!r}, terminology/valuesets/={term_val!r})"
            )

    # Vérifier que l'URL et l'ID correspondent
    if ig_vs.get("id") != term_vs.get("id"):
        errors.append(
            f"{vs_name} : id divergent "
            f"(ig/fsh-generated/={ig_vs.get('id')!r}, terminology/valuesets/={term_vs.get('id')!r})"
        )

    return errors


def check_valueset_codes(vs_name: str) -> list[str]:
    """Vérifie que les codes dans l'expansion terminology/valuesets/ correspondent
    au système CodeSystem référencé par la définition ig/fsh-generated/.

    Args:
        vs_name: Nom du ValueSet (ex. vs-togo-health-regions-fr).

    Returns:
        Liste des messages d'erreur (vide si tout est conforme).
    """
    errors: list[str] = []

    ig_path = _ig_valueset_path(vs_name)
    term_path = _terminology_valueset_path(vs_name)

    if not ig_path.exists() or not term_path.exists():
        return []

    ig_vs = _load_json(ig_path)
    term_vs = _load_json(term_path)

    # Extraire le système CodeSystem référencé par la définition ig/fsh-generated/
    ig_includes = ig_vs.get("compose", {}).get("include", [])
    ig_system = None
    for inc in ig_includes:
        sys_val = inc.get("system")
        if sys_val:
            ig_system = sys_val
            break

    if not ig_system:
        return [f"{vs_name} : aucun système CodeSystem trouvé dans ig/fsh-generated/"]

    # Extraire le système CodeSystem de l'expansion terminology/valuesets/
    term_includes = term_vs.get("compose", {}).get("include", [])
    term_system = None
    for inc in term_includes:
        sys_val = inc.get("system")
        if sys_val:
            term_system = sys_val
            break

    if ig_system != term_system:
        errors.append(
            f"{vs_name} : système CodeSystem divergent "
            f"(ig/fsh-generated/={ig_system}, terminology/valuesets/={term_system})"
        )

    # Extraire les codes de l'expansion
    term_codes: list[str] = []
    for inc in term_includes:
        for concept in inc.get("concept", []):
            code = concept.get("code")
            if code:
                term_codes.append(str(code))

    if not term_codes:
        errors.append(f"{vs_name} : aucun code trouvé dans l'expansion terminology/valuesets/")

    return errors


def check_all_value_sets() -> dict[str, Any]:
    """Exécute toutes les vérifications de parité des ValueSets.

    Returns:
        Dictionnaire avec les résultats de chaque vérification.
    """
    presence_errors = check_valueset_presence()

    metadata_errors: list[str] = []
    codes_errors: list[str] = []

    for vs_name in EXPECTED_VALUESET_NAMES:
        metadata_errors.extend(check_valueset_metadata(vs_name))
        codes_errors.extend(check_valueset_codes(vs_name))

    all_errors = presence_errors + metadata_errors + codes_errors

    return {
        "compliant": len(all_errors) == 0,
        "total_value_sets": len(EXPECTED_VALUESET_NAMES),
        "presence_errors": presence_errors,
        "metadata_errors": metadata_errors,
        "codes_errors": codes_errors,
        "total_errors": len(all_errors),
        "errors": all_errors,
    }
