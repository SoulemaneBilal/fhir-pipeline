"""Socle commun de traçabilité et configuration Pydantic v2 stricte pour le modèle canonique."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CanonicalBaseModel(BaseModel):
    """Modèle de base abstrait intégrant la traçabilité complète de bout en bout.

    Toutes les entités du modèle canonique héritent obligatoirement de ce socle.
    Il garantit :
        - La stricte conformité des types sans coercition implicite (strict=True)
        - L'interdiction des attributs non déclarés (extra="forbid")
        - L'immuabilité absolue des instances créées (frozen=True)
        - La validation à l'assignation (validate_assignment=True)
        - La traçabilité exhaustive vers la source de données d'origine (INV-01)
    """

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    source_file: str = Field(
        ...,
        min_length=1,
        description="Nom ou chemin relatif du fichier Parquet / table d'origine",
    )
    source_row: int = Field(
        ...,
        ge=0,
        description="Indice de ligne (0-based ou 1-based) dans la table d'ingestion d'origine",
    )
    source_id: str = Field(
        ...,
        min_length=1,
        description="Identifiant unique primaire dans le système source",
    )
    content_hash: str = Field(
        ...,
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
        description="Empreinte cryptographique SHA-256 (64 hex) de la ligne source",
    )
    ingested_at: datetime = Field(
        ...,
        description="Horodatage ISO 8601 UTC de première ingestion dans le lakehouse",
    )
    pipeline_version: str = Field(
        default="1.0.0",
        description="Version semver du pipeline fhir-pipeline",
    )
    processed_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="Horodatage ISO 8601 UTC de pivot vers le modèle canonique",
    )

    @model_validator(mode="before")
    @classmethod
    def _sanitize_sentinels_and_datetimes(cls, data: Any) -> Any:
        """Nettoie les sentinelles de nullité Parquet/Pandas et normalise les horodatages de traçabilité."""
        if not isinstance(data, dict):
            return data

        cleaned: dict[str, Any] = {}
        for key, val in data.items():
            # 1. Remplacement des sentinelles Parquet/Pandas (NaN, pd.NA) par None
            if (
                val is None
                or hasattr(val, "__class__")
                and val.__class__.__name__ == "NAType"
                or isinstance(val, float)
                and math.isnan(val)
            ):
                cleaned[key] = None
            # 2. Conversion contrôlée des chaînes ISO vers datetime pour les champs de traçabilité
            elif key in ("ingested_at", "processed_at") and isinstance(val, str):
                try:
                    v_clean = val.replace("Z", "+00:00")
                    dt = datetime.fromisoformat(v_clean)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=UTC)
                    cleaned[key] = dt
                except (ValueError, TypeError):
                    cleaned[key] = val
            elif key in ("ingested_at", "processed_at") and isinstance(val, datetime):
                if val.tzinfo is None:
                    cleaned[key] = val.replace(tzinfo=UTC)
                else:
                    cleaned[key] = val
            else:
                cleaned[key] = val

        return cleaned
