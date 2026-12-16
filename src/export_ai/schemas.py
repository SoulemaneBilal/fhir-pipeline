"""Schémas Pydantic v2 et structures de données pour les exports IA (Étape 17)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from pathlib import Path


class PseudonymizationConfig(BaseModel):
    """Paramètres cryptographiques de pseudonymisation salée (VAL-005)."""

    model_config = ConfigDict(extra="forbid")

    algorithm: str = "hmac-sha256"
    digest_hex_length: int = Field(default=32, ge=16, le=64)
    salt_env_var: str = "PSEUDONYMIZATION_SALT"
    min_salt_bytes: int = Field(default=32, ge=16)
    dev_fallback_salt: str = "dev_insecure_salt_replace_in_production_32bytes_min"


class AgeGroupRule(BaseModel):
    """Définition d'une tranche d'âge de généralisation."""

    model_config = ConfigDict(extra="forbid")

    label: str
    min_age: int
    max_age: int


class ForbiddenValuePattern(BaseModel):
    """Motif regex strictement interdit dans toute cellule textuelle exportée."""

    model_config = ConfigDict(extra="forbid")

    name: str
    pattern: str


class AiExportConfig(BaseModel):
    """Configuration déclarative YAML pour les exports analytiques IA."""

    model_config = ConfigDict(extra="forbid")

    version: str
    description: str
    cdm_schema: str = "cdm54"
    vocab_schema: str = "vocab"
    reference_year: int = 2025
    pseudonymization: PseudonymizationConfig = Field(default_factory=PseudonymizationConfig)
    age_groups: list[AgeGroupRule] = Field(default_factory=list)
    allowed_regions: list[str] = Field(default_factory=list)
    allowed_facility_levels: list[str] = Field(default_factory=list)
    condition_group_prefixes: dict[str, list[str]] = Field(default_factory=dict)
    forbidden_columns: list[str] = Field(default_factory=list)
    forbidden_value_patterns: list[ForbiddenValuePattern] = Field(default_factory=list)


@dataclass(frozen=True)
class PrivacyAuditResult:
    """Résultat de l'audit anti-fuite d'identifiants directs et k-anonymat."""

    passed: bool
    tables_scanned: int
    columns_scanned: int
    forbidden_column_hits: list[str] = field(default_factory=list)
    forbidden_value_hits: list[str] = field(default_factory=list)
    facility_name_hits: list[str] = field(default_factory=list)
    min_k_anonymity_qi: int = 0
    median_k_anonymity_qi: float = 0.0
    quasi_identifier_columns: tuple[str, ...] = (
        "gender_code",
        "age_group",
        "health_region_code",
    )


@dataclass(frozen=True)
class ExportedTableArtifact:
    """Métadonnées d'une table exportée et validée par Pandera."""

    table_name: str
    category: str
    row_count: int
    column_count: int
    pandera_validated: bool
    parquet_path: Path | None = None
    csv_path: Path | None = None
    parquet_sha256: str | None = None
    csv_sha256: str | None = None


@dataclass
class AiExportSummary:
    """Synthèse complète d'une exécution `pipeline export-ai generate`."""

    generated_at: str
    duckdb_path: Path
    output_dir: Path
    export_format: str
    with_csv_mirror: bool
    salt_source: str
    artifacts: list[ExportedTableArtifact] = field(default_factory=list)
    privacy_audit: PrivacyAuditResult | None = None
    manifest_path: Path | None = None
    dry_run: bool = False
