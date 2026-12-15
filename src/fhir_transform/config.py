"""Chargement et validation de la configuration déclarative YAML de mapping FHIR R4."""

from __future__ import annotations

from pathlib import Path

import yaml

from src.fhir_transform.schemas import FhirMappingConfig

DEFAULT_FHIR_MAPPING_CONFIG_PATH: Path = Path("config/fhir_mapping_rules.yaml")


def load_fhir_mapping_config(
    config_path: Path = DEFAULT_FHIR_MAPPING_CONFIG_PATH,
) -> FhirMappingConfig:
    """Charge et valide le catalogue YAML déclaratif des règles de mapping FHIR R4.

    Args:
        config_path: Chemin vers le fichier YAML de configuration.

    Returns:
        Instance validée de `FhirMappingConfig`.

    Raises:
        FileNotFoundError: Si le fichier de configuration n'existe pas.
        ValueError: Si le fichier YAML est vide ou mal structuré.
    """
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Fichier de règles FHIR introuvable : {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Le fichier de règles FHIR doit être un objet YAML : {path}")

    return FhirMappingConfig.model_validate(raw)
