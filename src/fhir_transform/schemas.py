"""Schémas Pydantic v2 et structures de données pour la transformation FHIR R4 (Étape 12)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from pathlib import Path


class BundleDefaultsConfig(BaseModel):
    """Paramètres par défaut de construction des Transaction Bundles."""

    model_config = ConfigDict(extra="forbid")

    bundle_size: int = Field(default=50, ge=1)
    request_method: Literal["PUT", "POST"] = "PUT"
    separate_measure_reports: bool = True


class CompositeObservationRule(BaseModel):
    """Règle déclarative d'assemblage d'observations composées (ex. tension artérielle)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    panel_loinc: str
    panel_display: str
    category: str = "vital-signs"
    component_loinc_codes: list[str]
    group_by: list[str] = Field(default_factory=lambda: ["mpi_id", "encounter_id"])


class CodedValueMapping(BaseModel):
    """Correspondance déclarative d'une valeur qualitative vers un Coding standard."""

    model_config = ConfigDict(extra="forbid")

    system: str
    code: str
    display: str


class CodeDisplayMapping(BaseModel):
    """Paire (code, display) pour un système codé prédéfini."""

    model_config = ConfigDict(extra="forbid")

    code: str
    display: str


class ObstetricalRulesConfig(BaseModel):
    """Codes obstétricaux soumis à l'invariant biologique INV-02."""

    model_config = ConfigDict(extra="forbid")

    snomed_codes: list[str]
    icd10_prefixes: list[str]


class FhirMappingConfig(BaseModel):
    """Configuration déclarative complète du moteur de transformation FHIR R4."""

    model_config = ConfigDict(extra="forbid")

    version: str
    description: str
    namespace_url: str
    traceability_system: str
    measure_canonical_url: str
    dependency_order: list[str]
    aggregate_resource_types: list[str] = Field(default_factory=lambda: ["MeasureReport"])
    bundle_defaults: BundleDefaultsConfig = Field(default_factory=BundleDefaultsConfig)
    composite_observations: dict[str, CompositeObservationRule] = Field(default_factory=dict)
    qualitative_value_mappings: dict[str, CodedValueMapping] = Field(default_factory=dict)
    encounter_class_mapping: dict[str, CodeDisplayMapping] = Field(default_factory=dict)
    pathology_group_mapping: dict[str, str] = Field(default_factory=dict)
    age_precision_mapping: dict[str, CodeDisplayMapping] = Field(default_factory=dict)
    observation_category_mapping: dict[str, CodeDisplayMapping] = Field(default_factory=dict)
    obstetrical_rules: ObstetricalRulesConfig


@dataclass(frozen=True)
class TraceabilityMeta:
    """Métadonnées obligatoires de traçabilité (AGENT.md §2 Principe #2)."""

    source_file: str
    source_row: int
    source_id: str
    ingested_at: str
    content_hash: str


@dataclass
class MappedResourceRecord:
    """Enregistrement interne d'une ressource FHIR R4 prête à être assemblée en Bundle."""

    resource_type: str
    fhir_id: str
    profile_url: str
    resource: dict[str, Any]
    traceability: TraceabilityMeta
    source_entity: str
    hierarchy_depth: int = 0


@dataclass(frozen=True)
class BrokenReference:
    """Référence FHIR non résolue détectée lors de l'audit référentiel."""

    source_resource_type: str
    source_fhir_id: str
    path: str
    target_reference: str


@dataclass
class ReferenceAuditResult:
    """Résultat de l'audit d'intégrité référentielle sur toutes les ressources générées."""

    total_references: int
    resolved_references: int
    broken_references: list[BrokenReference] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        """Retourne True uniquement si zéro référence n'est brisée."""
        return len(self.broken_references) == 0


@dataclass(frozen=True)
class FhirQuarantineRecord:
    """Enregistrement de quarantaine non-bloquante lors de la transformation FHIR R4."""

    entity_type: str
    source_id: str
    source_file: str
    source_row: int
    content_hash: str
    error_code: str
    error_message: str
    raw_payload_json: str


@dataclass
class FhirGenerationSummary:
    """Synthèse complète d'une exécution du pipeline de transformation FHIR R4."""

    counts_by_resource_type: dict[str, int]
    total_clinical_resources: int
    total_measure_reports: int
    clinical_bundle_count: int
    measure_report_bundle_count: int
    quarantine_count: int
    reference_audit: ReferenceAuditResult
    ig_validated_count: int = 0
    ig_invalid_count: int = 0
    output_files: list[Path] = field(default_factory=list)
    manifest_sha256: str = ""
    dry_run: bool = False
