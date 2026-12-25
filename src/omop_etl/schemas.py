"""Schémas Pydantic v2 et structures de données pour l'ETL OMOP CDM 5.4 (Étape 15)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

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
    # --- Valeurs par défaut externalisées (configurable via YAML) ---
    default_dates: dict[str, str] = Field(default_factory=dict)
    default_quantities: dict[str, Any] = Field(default_factory=dict)
    default_concepts: dict[str, int] = Field(default_factory=dict)
    truncation_lengths: dict[str, int] = Field(default_factory=dict)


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


# ==============================================================================
# Étape 16 : Schémas Achilles et Data Quality Dashboard (Cadre de Kahn)
# ==============================================================================


class DqdThresholdsConfig(BaseModel):
    """Seuils numériques configurables pour les contrôles DQD."""

    model_config = ConfigDict(extra="forbid")

    max_concept_zero_pct: float = Field(default=5.0, ge=0.0, le=100.0)
    min_vocab_full_concepts: int = Field(default=10000, ge=1)
    max_age_years: int = Field(default=120, ge=1)


class PlausibilityRangeRule(BaseModel):
    """Bornes physiologiques de plausibilité atemporelle pour un code LOINC."""

    model_config = ConfigDict(extra="forbid")

    check_id: str
    loinc_code: str
    label: str
    unit_source_value: str
    min_value: float
    max_value: float


class JustifiedExceptionRule(BaseModel):
    """Exception contextuelle documentée convertissant FAIL en FAIL_JUSTIFIED."""

    model_config = ConfigDict(extra="forbid")

    check_id: str
    reason: str
    reference: str
    mitigation: str


class OmopDqdConfig(BaseModel):
    """Configuration déclarative YAML pour Achilles et le Data Quality Dashboard."""

    model_config = ConfigDict(extra="forbid")

    version: str
    description: str
    cdm_schema: str = "cdm54"
    vocab_schema: str = "vocab"
    results_schema: str = "results"
    cdm_version: str = "v5.4"
    dhis2_parquet_path: str = "data/gold/omop/gold_dhis2_indicators.parquet"
    thresholds: DqdThresholdsConfig = Field(default_factory=DqdThresholdsConfig)
    plausibility_ranges: list[PlausibilityRangeRule] = Field(default_factory=list)
    female_only_procedure_source_codes: list[str] = Field(default_factory=list)
    female_only_condition_source_codes: list[str] = Field(default_factory=list)
    justified_exceptions: list[JustifiedExceptionRule] = Field(default_factory=list)

    def exception_map(self) -> dict[str, JustifiedExceptionRule]:
        """Indexe les exceptions justifiées par identifiant de contrôle."""
        return {exc.check_id: exc for exc in self.justified_exceptions}


@dataclass(frozen=True)
class AchillesAnalysisSummary:
    """Synthèse d'une analyse Achilles exécutée."""

    analysis_id: int
    analysis_name: str
    category: str
    row_count: int
    is_distribution: bool = False


@dataclass(frozen=True)
class AchillesNumericDistribution:
    """Distribution statistique Achilles (analysis_id 1815 / 101 / 102)."""

    analysis_id: int
    concept_id: int
    concept_name: str
    unit_source_value: str
    count_value: int
    min_value: float
    p10_value: float
    p25_value: float
    median_value: float
    p75_value: float
    p90_value: float
    max_value: float
    avg_value: float
    stdev_value: float


@dataclass
class AchillesReport:
    """Rapport consolidé de caractérisation Achilles sur OMOP CDM 5.4."""

    engine_used: str
    cdm_source_name: str
    cdm_version: str
    person_count: int
    analyses_executed: int
    total_result_rows: int
    total_dist_rows: int
    gender_distribution: dict[str, int] = field(default_factory=dict)
    age_pyramid: dict[str, int] = field(default_factory=dict)
    visit_type_distribution: dict[str, int] = field(default_factory=dict)
    top_conditions: list[dict[str, object]] = field(default_factory=list)
    top_drugs: list[dict[str, object]] = field(default_factory=list)
    top_procedures: list[dict[str, object]] = field(default_factory=list)
    measurement_distributions: list[AchillesNumericDistribution] = field(default_factory=list)
    analyses: list[AchillesAnalysisSummary] = field(default_factory=list)


@dataclass(frozen=True)
class DqdCheckResult:
    """Résultat unitaire d'un contrôle du Data Quality Dashboard (cadre de Kahn)."""

    check_id: str
    check_name: str
    category: str
    subcategory: str
    context: str
    cdm_table: str
    cdm_field: str
    num_violated_rows: int
    num_denominator_rows: int
    pct_violated_rows: float
    threshold_pct: float
    status: str
    description: str
    sql_query: str
    justification: str | None = None
    reference: str | None = None
    mitigation: str | None = None


@dataclass(frozen=True)
class DqdCategorySummary:
    """Synthèse des contrôles DQD pour une catégorie du cadre de Kahn."""

    category: str
    total: int
    passed: int
    failed_justified: int
    failed_blocking: int
    raw_pass_rate: float
    adjusted_pass_rate: float


@dataclass
class DqdReport:
    """Rapport complet Achilles + Data Quality Dashboard (Étape 16)."""

    generated_at: str
    execution_seconds: float
    engine_used: str
    duckdb_path: Path | None
    total_checks: int
    passed_checks: int
    failed_justified_checks: int
    failed_blocking_checks: int
    raw_pass_rate: float
    adjusted_pass_rate: float
    by_category: list[DqdCategorySummary] = field(default_factory=list)
    checks: list[DqdCheckResult] = field(default_factory=list)
    achilles: AchillesReport | None = None
    report_md_path: Path | None = None
    report_json_path: Path | None = None
    achilles_results_json_path: Path | None = None
    achilles_dist_json_path: Path | None = None
    dry_run: bool = False
