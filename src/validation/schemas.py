"""Schémas et structures de données pour la validation officielle HL7 et la quarantaine (Étape 13)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from pathlib import Path


class IssueSeverity(StrEnum):
    """Niveaux de sévérité normalisés d'un message de validation HL7 FHIR."""

    ERROR = "error"
    WARNING = "warning"
    INFORMATION = "information"


@dataclass(frozen=True)
class ValidationIssue:
    """Message unitaire classé issu d'un OperationOutcome HL7 ou du moteur IG Togo."""

    severity: IssueSeverity
    code: str
    path: str
    message: str
    bundle_file: str
    entry_index: int | None = None
    resource_type: str | None = None
    resource_id: str | None = None


@dataclass
class BundleValidationResult:
    """Résultat de validation d'un Bundle FHIR R4."""

    bundle_file: str
    engine: Literal["hl7_java", "togo_ig_local"]
    total_entries: int
    valid_entries: int
    error_entries: int
    issues: list[ValidationIssue] = field(default_factory=list)
    raw_log: str = ""

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == IssueSeverity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == IssueSeverity.WARNING)

    @property
    def information_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == IssueSeverity.INFORMATION)


@dataclass(frozen=True)
class RejectionRecord:
    """Entrée du registre des rejets de validation FHIR (Parquet et JSONL)."""

    bundle_file: str
    entry_index: int
    resource_type: str
    resource_id: str
    profile_url: str
    severity: str
    issue_code: str
    fhir_path: str
    message: str
    source_file: str
    source_row: int
    content_hash: str
    raw_resource_json: str


@dataclass(frozen=True)
class DomainRecoveryMetrics:
    """Métriques de récupération d'un domaine clinique face à la vérité terrain (Étape 3)."""

    domain: str
    truth_count: int
    validated_fhir_count: int
    equivalent_truth_recovered: int
    quarantined_upstream_count: int
    quarantined_validation_count: int

    @property
    def recovery_rate(self) -> float:
        """Pourcentage de lignes de vérité terrain récupérées en ressources FHIR valides."""
        if self.truth_count <= 0:
            return 100.0
        return round((self.equivalent_truth_recovered / self.truth_count) * 100.0, 2)

    @property
    def accounted_rate(self) -> float:
        """Pourcentage de lignes de vérité terrain expliquées (validées + quarantaine tracée)."""
        if self.truth_count <= 0:
            return 100.0
        accounted = min(
            self.truth_count,
            self.equivalent_truth_recovered
            + self.quarantined_upstream_count
            + self.quarantined_validation_count,
        )
        return round((accounted / self.truth_count) * 100.0, 2)


@dataclass
class ValidationRunSummary:
    """Synthèse complète d'une exécution de validation officielle et quarantaine (Étape 13)."""

    engine_used: Literal["hl7_java", "togo_ig_local"]
    bundles_scanned: int
    total_resources_scanned: int
    valid_resources_count: int
    quarantined_resources_count: int
    error_count: int
    warning_count: int
    information_count: int
    final_bundles_written: int
    recovery_metrics: list[DomainRecoveryMetrics] = field(default_factory=list)
    overall_recovery_rate: float = 0.0
    overall_accounted_rate: float = 0.0
    dhis2_indicators_validated: int = 0
    dhis2_indicators_truth: int = 0
    rejection_parquet_path: Path | None = None
    rejection_jsonl_path: Path | None = None
    report_md_path: Path | None = None
    report_json_path: Path | None = None
    dry_run: bool = False
