"""Schémas Pydantic et PyArrow pour le moteur de nettoyage et normalisation Silver.

Définit les contrats de données pour :
- Les résultats unitaires d'application de règles (RuleResult)
- La configuration déclarative des règles (CleaningRuleConfig, CleaningConfig)
- Le journal d'audit des modifications de cellules (CleaningAuditRecord)
- Les enregistrements de lignes isolées en quarantaine (QuarantineRecord)
- Le bilan récapitulatif d'exécution (CleaningSummary)
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
from pydantic import BaseModel, Field, field_validator


class RuleResult(BaseModel):
    """Résultat de l'application d'une règle de nettoyage sur une valeur unitaire."""

    cleaned_value: Any
    is_modified: bool
    rule_id: str
    original_value: Any = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class CleaningRuleConfig(BaseModel):
    """Configuration déclarative d'une règle unitaire de nettoyage."""

    rule_id: str
    name: str
    category: str
    description: str
    target_tables: list[str] = Field(default_factory=list)
    target_columns: list[str] = Field(default_factory=list)
    enabled: bool = True
    parameters: dict[str, Any] = Field(default_factory=dict)


class CleaningConfig(BaseModel):
    """Paramètres globaux d'exécution du moteur de nettoyage Silver."""

    rules_config_path: Path | None = None
    enabled_rules: list[str] | None = None
    reference_geography_path: Path = Path("data/reference/togo_health_geography.parquet")
    default_ref_year: int = 2024
    quarantine_on_error: bool = True


class CleaningAuditRecord(BaseModel):
    """Entrée unique dans le journal d'audit traçant 100% des modifications de cellules."""

    table_name: str
    source_row: int
    column_name: str
    original_value: str | None = None
    cleaned_value: str | None = None
    rule_applied: str
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))

    @field_validator("original_value", "cleaned_value", mode="before")
    @classmethod
    def convert_to_str_or_none(cls, v: Any) -> str | None:
        """Convertit toute valeur source en chaîne ou None pour sérialisation uniforme."""
        if v is None:
            return None
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None
        s = str(v)
        if s in ("<NA>", "nan", "None"):
            return None
        return s


CLEANING_AUDIT_LOG_SCHEMA: pa.Schema = pa.schema(
    [
        ("table_name", pa.string()),
        ("source_row", pa.int64()),
        ("column_name", pa.string()),
        ("original_value", pa.string()),
        ("cleaned_value", pa.string()),
        ("rule_applied", pa.string()),
        ("timestamp", pa.string()),
    ]
)


class QuarantineRecord(BaseModel):
    """Enregistrement d'une ligne non résolvable isolée vers data/quarantine/."""

    table_name: str
    source_row: int
    source_file: str
    reason_code: str
    error_message: str
    raw_record: dict[str, Any] = Field(default_factory=dict)
    quarantined_at: str = Field(
        default_factory=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    )


SILVER_QUARANTINE_SCHEMA: pa.Schema = pa.schema(
    [
        ("table_name", pa.string()),
        ("source_row", pa.int64()),
        ("source_file", pa.string()),
        ("reason_code", pa.string()),
        ("error_message", pa.string()),
        ("raw_record_json", pa.string()),
        ("quarantined_at", pa.string()),
    ]
)


class CleaningSummary(BaseModel):
    """Bilan synthétique de l'exécution du nettoyage sur un lot de tables."""

    tables_processed: int = 0
    rows_processed: int = 0
    modifications_count: int = 0
    quarantined_count: int = 0
    duration_seconds: float = 0.0

    @property
    def total_modifications(self) -> int:
        """Alias pour modifications_count."""
        return self.modifications_count

    @property
    def total_quarantined(self) -> int:
        """Alias pour quarantined_count."""
        return self.quarantined_count
