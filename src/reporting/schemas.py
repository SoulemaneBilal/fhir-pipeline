"""Schémas Pydantic v2 structurant le Rapport Avant / Après consolidé (Étape 18)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DimensionComparisonRow(BaseModel):
    """Comparaison Avant (Bronze) vs Après (Silver) sur une dimension qualité DAMA/ISO."""

    model_config = ConfigDict(extra="forbid")

    dimension: str
    label_fr: str
    bronze_score: float
    silver_score: float
    delta_pct: float


class CleaningRuleImpactRow(BaseModel):
    """Impact quantifié d'une règle déclarative de nettoyage Silver."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    modifications_count: int
    affected_tables: list[str] = Field(default_factory=list)


class QualityComparisonSection(BaseModel):
    """Pilier 1 : Qualité initiale vs finale (Bronze -> Silver -> Gold FHIR / OMOP / IA)."""

    model_config = ConfigDict(extra="forbid")

    rows_analyzed_bronze: int
    rows_analyzed_silver: int
    bronze_overall_score: float
    silver_overall_score: float
    delta_overall_pct: float
    bronze_issues_detected: int
    silver_issues_detected: int
    issues_resolved: int
    alterations_injected: int
    alterations_detected: int
    alterations_recall_pct: float
    total_cells_cleaned: int
    dimensions: list[DimensionComparisonRow] = Field(default_factory=list)
    cleaning_by_rule: list[CleaningRuleImpactRow] = Field(default_factory=list)
    fhir_resources_validated: int
    fhir_valid_rate_pct: float
    omop_fk_orphans: int
    omop_dqd_total_checks: int
    omop_dqd_passed_checks: int
    omop_dqd_justified_checks: int
    omop_dqd_blocking_checks: int
    omop_dqd_raw_pass_rate_pct: float
    omop_dqd_adjusted_pass_rate_pct: float
    ai_pandera_tables_total: int
    ai_pandera_tables_passed: int
    ai_direct_identifier_leaks: int


class DomainRecoveryRow(BaseModel):
    """Taux de récupération par domaine clinique face à la vérité terrain."""

    model_config = ConfigDict(extra="forbid")

    domain: str
    truth_count: int
    recovered_count: int
    quarantined_upstream: int
    quarantined_validation: int
    recovery_rate_pct: float
    accounted_rate_pct: float


class RecoverySection(BaseModel):
    """Pilier 2 : Taux de récupération clinique et agrégats DHIS2 contre la vérité terrain."""

    model_config = ConfigDict(extra="forbid")

    clinical_truth_total: int
    clinical_recovered_total: int
    clinical_quarantined_total: int
    overall_recovery_rate_pct: float
    overall_accounted_rate_pct: float
    dhis2_truth_count: int
    dhis2_recovered_count: int
    dhis2_recovery_rate_pct: float
    by_domain: list[DomainRecoveryRow] = Field(default_factory=list)


class RejectionCauseRow(BaseModel):
    """Ventilation des rejets et mises en quarantaine par couche et cause racine."""

    model_config = ConfigDict(extra="forbid")

    layer: str
    entity_type: str
    error_code: str
    normalized_cause: str
    count: int
    share_pct: float


class RejectionsSection(BaseModel):
    """Pilier 3 : Registre consolidé des rejets par cause sur toutes les couches."""

    model_config = ConfigDict(extra="forbid")

    total_rejected: int
    by_layer: dict[str, int] = Field(default_factory=dict)
    by_cause: list[RejectionCauseRow] = Field(default_factory=list)


class TerminologyDomainRow(BaseModel):
    """Taux de mapping terminologique et couverture OMOP par domaine."""

    model_config = ConfigDict(extra="forbid")

    domain: str
    total_terms: int
    total_occurrences: int
    exact_count: int
    approximate_count: int
    manual_review_count: int
    validated_count: int
    to_review_count: int
    exact_rate_pct: float
    mapping_rate_pct: float
    omop_total_rows: int
    omop_concept_zero_rows: int
    omop_concept_zero_rate_pct: float


class TerminologySection(BaseModel):
    """Pilier 4 : Bilan du mapping terminologique (Étape 10) et concept 0 OMOP (Étape 15)."""

    model_config = ConfigDict(extra="forbid")

    total_distinct_terms: int
    total_clinical_occurrences: int
    threshold_rapidfuzz_pct: float
    overall_exact_rate_pct: float
    overall_mapping_rate_pct: float
    overall_omop_concept_zero_rate_pct: float
    by_domain: list[TerminologyDomainRow] = Field(default_factory=list)


class PatientMatchingSection(BaseModel):
    """Pilier 5 : Performance du rapprochement de patients MPI Splink (Étape 8)."""

    model_config = ConfigDict(extra="forbid")

    silver_input_records: int
    mpi_master_patients: int
    duplicates_consolidated: int
    threshold_match: float
    threshold_review: float
    ground_truth_duplicate_pairs: int
    detected_duplicate_pairs: int
    tp: int
    fp: int
    fn: int
    tn: int
    precision_pct: float
    recall_pct: float
    f1_score_pct: float


class BeforeAfterReport(BaseModel):
    """Rapport consolidé Avant / Après de bout en bout (Étape 18)."""

    model_config = ConfigDict(extra="forbid")

    report_version: str = "1.0.0"
    generated_at: str
    workspace_dir: str
    bootstrapped_from_clean: bool
    bootstrap_commands_executed: int
    quality: QualityComparisonSection
    recovery: RecoverySection
    rejections: RejectionsSection
    terminology: TerminologySection
    patient_matching: PatientMatchingSection
