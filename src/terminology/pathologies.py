"""Catalogue des pathologies prioritaires du Togo et mock terminologique OHDSI OMOP CDM 5.4.

Conforme aux spécifications R3 d'ORIGINAL_REQUEST.md, PROJECT.md, ADR D-09 et VAL-002.
Fournit :
- L'inventaire des 9 pathologies prioritaires togolaises :
  Paludisme (Malaria), Infections Respiratoires Aiguës (IRA/ARI),
  Maladies diarrhéiques (Diarrhea), VIH/SIDA (HIV), Tuberculose (TB),
  Hypertension artérielle (HTA), Diabète (Diabetes), Santé maternelle et infantile (SMI),
  et Malnutrition (complétée par les vaccins essentiels PEV).
- Les cartographies vers CIM-10 (ICD-10), SNOMED CT, LOINC et ATC.
- La génération et validation du jeu de données mock Parquet Athena / OMOP CDM 5.4 (< 1 Mo).

Les données cliniques (catalogue des pathologies et concepts mock) sont externalisées
dans des fichiers YAML versionnés sous ``config/`` pour séparer les référentiels cliniques
de la logique d'exécution (voir ``config/priority_pathologies.yaml`` et
``config/mock_concepts.yaml``).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

# Chemin par défaut du fichier Parquet mock terminologique (< 1 Mo, ADR D-09)
DEFAULT_VOCAB_PARQUET_PATH = Path("terminology/sample_vocabularies.parquet")

# Répertoire de configuration contenant les référentiels externes (données codées en dur externalisées)
# Le fichier se trouve à src/terminology/pathologies.py, donc la racine du projet est parent.parent.parent
_CONFIG_DIR = Path(__file__).resolve().parent.parent.parent / "config"
PRIORITY_PATHOLOGIES_YAML = _CONFIG_DIR / "priority_pathologies.yaml"
MOCK_CONCEPTS_YAML = _CONFIG_DIR / "mock_concepts.yaml"


def _load_priority_pathologies_catalog() -> dict[str, dict[str, Any]]:
    """Charge le catalogue des pathologies depuis le fichier YAML externe."""
    with open(PRIORITY_PATHOLOGIES_YAML, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _load_mock_concepts_catalog() -> list[dict[str, Any]]:
    """Charge le catalogue des concepts mock depuis le fichier YAML externe."""
    with open(MOCK_CONCEPTS_YAML, encoding="utf-8") as f:
        return yaml.safe_load(f)


# 9 Pathologies prioritaires officielles du Togo (VAL-002, PROJECT.md)
PRIORITY_PATHOLOGY_GROUPS: list[str] = [
    "Malaria",
    "ARI",
    "Diarrhea",
    "HIV",
    "TB",
    "HTA",
    "Diabetes",
    "SMI",
    "Malnutrition",
]

# Vocabulaires standards pivots obligatoires
STANDARD_VOCABULARIES: set[str] = {"ICD10", "SNOMED", "LOINC", "ATC"}

# Domaines OMOP valides
VALID_OMOP_DOMAINS: set[str] = {
    "Condition",
    "Measurement",
    "Observation",
    "Drug",
    "Procedure",
}

# Catalogues chargés depuis les fichiers YAML externes (externalisation des données codées en dur)
PRIORITY_PATHOLOGIES_CATALOG: dict[str, dict[str, Any]] = _load_priority_pathologies_catalog()
MOCK_CONCEPTS_CATALOG: list[dict[str, Any]] = _load_mock_concepts_catalog()


def get_priority_pathologies() -> dict[str, dict[str, Any]]:
    """Renvoie le catalogue exhaustif des 9 pathologies prioritaires togolaises et leurs correspondances."""
    return PRIORITY_PATHOLOGIES_CATALOG


def load_sample_vocabularies(
    parquet_path: Path | str | None = None,
) -> pd.DataFrame:
    """Charge le catalogue mock terminologique Parquet dans un DataFrame pandas."""
    path = Path(parquet_path) if parquet_path else DEFAULT_VOCAB_PARQUET_PATH
    if not path.exists():
        raise FileNotFoundError(
            f"Fichier Parquet terminologique introuvable : {path}. "
            "Exécutez generate_sample_vocabularies() au préalable."
        )
    return pd.read_parquet(path)


def validate_sample_vocabularies(
    df_or_table: pd.DataFrame | pa.Table | Path | str,
) -> list[str]:
    """Valide la conformité du catalogue terminologique selon les règles OMOP CDM 5.4 et ADR D-09.

    Args:
        df_or_table: DataFrame pandas, Table PyArrow ou chemin vers un fichier Parquet.

    Returns:
        Liste des messages d'erreurs détectés (vide si le catalogue est conforme).
    """
    errors: list[str] = []

    # 1. Résolution du DataFrame
    if isinstance(df_or_table, (str, Path)):
        p = Path(df_or_table)
        if not p.exists():
            return [f"Fichier Parquet inexistant : {p}"]
        df = pd.read_parquet(p)
    elif isinstance(df_or_table, pa.Table):
        df = df_or_table.to_pandas()
    elif isinstance(df_or_table, pd.DataFrame):
        df = df_or_table
    else:
        return [f"Type non supporté pour df_or_table : {type(df_or_table)}"]

    if df.empty:
        return ["Le jeu de données de vocabulaires est vide."]

    # 2. Vérification des colonnes obligatoires
    required_columns = {
        "concept_name",
        "domain_id",
        "vocabulary_id",
        "concept_code",
        "pathology_group",
    }
    present_cols = set(df.columns)
    missing_cols = required_columns - present_cols
    if missing_cols:
        errors.append(f"Colonnes obligatoires manquantes : {sorted(missing_cols)}")

    # Vérification présence de colonne ID
    if "concept_id" not in present_cols and "omop_concept_id" not in present_cols:
        errors.append("Colonne d'identifiant (concept_id ou omop_concept_id) manquante")

    if errors:
        return errors

    id_col = "concept_id" if "concept_id" in present_cols else "omop_concept_id"

    # 3. Non-vacuité et unicité de concept_id
    if df[id_col].isnull().any():
        null_count = int(df[id_col].isnull().sum())
        errors.append(f"La colonne '{id_col}' contient {null_count} valeurs nulles")
    if not df[id_col].is_unique:
        duplicates = df[df[id_col].duplicated(keep=False)][id_col].tolist()
        errors.append(f"Identifiants dupliqués dans '{id_col}' : {duplicates[:5]}")

    # 4. Non-vacuité des colonnes concept_code, concept_name, vocabulary_id
    for col in ["concept_code", "concept_name", "vocabulary_id"]:
        if col in df.columns:
            if df[col].isnull().any():
                null_count = int(df[col].isnull().sum())
                errors.append(f"La colonne '{col}' contient {null_count} valeurs nulles")
            empty_count = int((df[col].astype(str).str.strip() == "").sum())
            if empty_count > 0:
                errors.append(f"La colonne '{col}' contient {empty_count} chaînes vides")

    # 5. Domaines OMOP autorisés
    if "domain_id" in df.columns:
        present_domains = set(df["domain_id"].dropna().unique())
        invalid_domains = present_domains - VALID_OMOP_DOMAINS
        if invalid_domains:
            errors.append(f"Domaines OMOP non autorisés détectés : {sorted(invalid_domains)}")

    # 6. Vocabulaires cibles autorisés et présence des 4 pivots
    if "vocabulary_id" in df.columns:
        present_vocabs = set(df["vocabulary_id"].dropna().astype(str).str.strip().unique())
        invalid_vocabs = present_vocabs - STANDARD_VOCABULARIES
        if invalid_vocabs:
            errors.append(f"Vocabulaires non autorisés détectés : {sorted(invalid_vocabs)}")

        # Normalisation pour tolérer variantes de casse et tirets
        norm_vocabs = {v.replace("-", "").replace(" ", "").upper() for v in present_vocabs}
        missing_pivots = [
            v for v in STANDARD_VOCABULARIES if not any(v in nv for nv in norm_vocabs)
        ]
        if missing_pivots:
            errors.append(f"Vocabulaires pivots manquants : {sorted(missing_pivots)}")

    # 7. Présence des 9 pathologies prioritaires togolaises
    if "pathology_group" in df.columns:
        present_groups_upper = {g.strip().upper() for g in df["pathology_group"].dropna().unique()}
        missing_groups = [
            g for g in PRIORITY_PATHOLOGY_GROUPS if g.upper() not in present_groups_upper
        ]
        if missing_groups:
            errors.append(f"Pathologies prioritaires manquantes : {sorted(missing_groups)}")

    return errors


def generate_sample_vocabularies(
    output_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
) -> Path:
    """Génère de manière déterministe le catalogue terminologique Parquet (< 1 Mo).

    Args:
        output_path: Chemin cible du fichier Parquet à écrire.

    Returns:
        Path vers le fichier Parquet généré.
    """
    out = Path(output_path)
    df = pd.DataFrame(MOCK_CONCEPTS_CATALOG)

    # Validation interne rigoureuse
    validation_errors = validate_sample_vocabularies(df)
    if validation_errors:
        raise ValueError(f"Échec de validation du catalogue mock : {validation_errors}")

    out.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pandas(df)
    pq.write_table(table, out, compression="snappy")

    file_size = os.path.getsize(out)
    if file_size >= 1_000_000:
        raise ValueError(
            f"VIOLATION ADR D-09 : La taille du fichier ({file_size} octets) "
            "dépasse la limite absolue de 1 000 000 octets"
        )

    return out


if __name__ == "__main__":
    generate_sample_vocabularies()
