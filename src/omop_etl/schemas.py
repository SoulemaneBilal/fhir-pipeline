"""Schémas Pydantic v2 et structures de données pour l'ETL OMOP CDM 5.4 (Étape 15)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from pathlib import Path


class CdmMetadataConfig(BaseModel):
    """Métadonnées de la table `CDM_SOURCE` OMOP CDM 5.4."""

    model_config = ConfigDict(extra="forbid")

    cdm_source_name: str
    cdm_source_abbreviation: str
    cdm_holder: str
    source_description: str
    cdm_version: str = "v5.4"
    cdm_version_concept_id: int = 756265
    vocabulary_version: str = "Athena Togo Mock v1.0"
    source_release_date: str = "2025-12-31"
    cdm_release_date: str = "2025-12-31"


class OmopMappingConfig(BaseModel):
    """Configuration déclarative YAML pour la transformation FHIR -> OMOP CDM 5.4."""

    model_config = ConfigDict(extra="forbid")

    version: str
    description: str
    cdm_metadata: CdmMetadataConfig
    type_concepts: dict[str, int] = Field(default_factory=dict)
    gender_concepts: dict[str, int] = Field(default_factory=dict)
    visit_concepts: dict[str, int] = Field(default_factory=dict)
    place_of_service_concepts: dict[str, int] = Field(default_factory=dict)
    country_concept_id: int = 4075697
    unit_concepts: dict[str, int] = Field(default_factory=dict)
    qualitative_value_concepts: dict[str, int] = Field(default_factory=dict)
    pev_to_atc_mapping: dict[str, str] = Field(default_factory=dict)
    immunization_procedure_trace: bool = False


@dataclass(frozen=True)
class DomainConceptMetrics:
    """Statistiques de couverture conceptuelle (`concept_id = 0`) d'un domaine OMOP."""

    domain: str
    table_name: str
    total_rows: int
    mapped_rows: int
    concept_zero_rows: int
    unmapped_source_values: list[str] = field(default_factory=list)

    @property
    def concept_zero_rate(self) -> float:
        """Pourcentage de lignes affectées au concept 0 (non apparié)."""
        if self.total_rows <= 0:
            return 0.0
        return round((self.concept_zero_rows / self.total_rows) * 100.0, 2)

    @property
    def mapped_rate(self) -> float:
        """Pourcentage de lignes mappées vers un concept standard (> 0)."""
        if self.total_rows <= 0:
            return 100.0
        return round((self.mapped_rows / self.total_rows) * 100.0, 2)


@dataclass(frozen=True)
class ForeignKeyCheckResult:
    """Résultat d'une vérification SQL d'intégrité référentielle OMOP."""

    check_name: str
    child_table: str
    parent_table: str
    orphan_count: int

    @property
    def passed(self) -> bool:
        return self.orphan_count == 0


@dataclass
class ReferentialIntegrityReport:
    """Rapport consolidé d'intégrité référentielle OMOP CDM 5.4."""

    checks: list[ForeignKeyCheckResult] = field(default_factory=list)

    @property
    def total_orphans(self) -> int:
        return sum(c.orphan_count for c in self.checks)

    @property
    def is_clean(self) -> bool:
        return self.total_orphans == 0


@dataclass
class OmopEtlSummary:
    """Synthèse complète d'une exécution de l'ETL FHIR -> OMOP CDM 5.4."""

    table_counts: dict[str, int]
    expected_fhir_counts: dict[str, int]
    counts_match: bool
    dhis2_isolated_count: int
    dhis2_leaked_in_clinical: int
    referential_integrity: ReferentialIntegrityReport
    concept_metrics: list[DomainConceptMetrics] = field(default_factory=list)
    overall_concept_zero_rate: float = 0.0
    duckdb_path: Path | None = None
    dhis2_parquet_path: Path | None = None
    report_md_path: Path | None = None
    report_json_path: Path | None = None
    postgres_loaded: bool = False
    dry_run: bool = False
