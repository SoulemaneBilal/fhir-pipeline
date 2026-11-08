"""Schémas Pydantic v2 stricts et énumérations pour l'alignement terminologique (Étape 10).

Conforme aux spécifications d'ORIGINAL_REQUEST.md, PROJECT.md, AGENT.md (§6, §7, §10),
ADR D-09 et VAL-002.

Ce module définit :
- Les énumérations `MappingLevel`, `MappingMethod`, `MappingStatus` ('validé' / 'à revoir').
- Le modèle immuable `TerminologyMappingRecord` garantissant par construction :
  * L'interdiction absolue du statut 'validé' pour tout alignement approché (`APPROXIMATE`).
  * L'interdiction absolue de promouvoir un `target_code` ou un `omop_concept_id > 0` sous le seuil (`MANUAL_REVIEW`).
- Les modèles de synthèse et d'audit `DomainMappingMetrics`, `TerminologyMappingReport` et `AthenaCacheResult`.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class MappingLevel(StrEnum):
    """Niveau de la hiérarchie d'alignement terminologique à 3 niveaux."""

    EXACT = "EXACT"
    APPROXIMATE = "APPROXIMATE"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class MappingMethod(StrEnum):
    """Méthode technique employée pour résoudre l'alignement terminologique."""

    EXACT_CODE = "EXACT_CODE"
    EXACT_TERM = "EXACT_TERM"
    APPROXIMATE_RAPIDFUZZ = "APPROXIMATE_RAPIDFUZZ"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class MappingStatus(StrEnum):
    """Statut réglementaire de validation clinique de l'alignement (AGENT.md §6 & §10)."""

    VALIDATED = "validé"
    TO_REVIEW = "à revoir"


class TerminologyMappingRecord(BaseModel):
    """Enregistrement d'alignement terminologique unitaire validé sous Pydantic v2 strict."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    mapping_id: str = Field(min_length=1, description="Identifiant déterministe UUID v5.")
    domain: str = Field(min_length=1, description="Domaine OMOP (Condition, Measurement, Drug...).")
    pathology_group: str | None = Field(
        default=None, description="Groupe de pathologie prioritaire togolaise (ex. Malaria, HTA)."
    )
    source_system: str | None = Field(
        default=None, description="URI ou système d'origine du code source."
    )
    source_code: str | None = Field(default=None, description="Code source brut s'il est fourni.")
    source_term: str = Field(description="Libellé clinique brut observé à la source.")
    normalized_source_term: str = Field(
        description="Libellé clinique normalisé (minuscules, sans accents NFKD)."
    )
    target_system: str | None = Field(
        default=None, description="URI FHIR canonique du système terminologique cible."
    )
    target_vocabulary_id: str | None = Field(
        default=None, description="Identifiant du vocabulaire cible (ICD10, SNOMED, LOINC, ATC)."
    )
    target_code: str | None = Field(
        default=None,
        description="Code standardisé cible retenu (obligatoirement None si MANUAL_REVIEW).",
    )
    target_display: str | None = Field(
        default=None, description="Libellé standard international (anglais OMOP/Athena)."
    )
    target_display_fr: str | None = Field(default=None, description="Libellé officiel en français.")
    omop_concept_id: int = Field(
        ge=0, description="Identifiant concept_id OMOP CDM 5.4 (0 si non mappé / MANUAL_REVIEW)."
    )
    standard_concept_id: int = Field(
        ge=0, description="Identifiant du concept standard OMOP pivot (0 si non mappé)."
    )
    mapping_level: MappingLevel = Field(
        description="Niveau d'alignement (EXACT, APPROXIMATE, MANUAL_REVIEW)."
    )
    mapping_method: MappingMethod = Field(description="Méthode d'alignement appliquée.")
    similarity_score: float = Field(
        ge=0.0, le=100.0, description="Score de similarité RapidFuzz dans [0.0, 100.0]."
    )
    threshold_applied: float = Field(
        gt=0.0, le=100.0, description="Seuil de similarité minimale appliqué."
    )
    status: MappingStatus = Field(
        description="Statut réglementaire ('validé' uniquement pour EXACT, 'à revoir' sinon)."
    )
    review_reason: str | None = Field(
        default=None, description="Motif explicite d'orientation vers la revue humaine."
    )
    candidate_code: str | None = Field(
        default=None,
        description="Meilleur code candidat observé (conservé à titre indicatif pour revue humaine).",
    )
    candidate_display_fr: str | None = Field(
        default=None,
        description="Libellé français du meilleur candidat observé.",
    )
    occurrence_count: int = Field(
        default=1, ge=1, description="Nombre d'occurrences observées dans le Lakehouse."
    )

    @field_validator("mapping_level", mode="before")
    @classmethod
    def _coerce_mapping_level(cls, val: object) -> object:
        if isinstance(val, MappingLevel):
            return val
        if isinstance(val, str):
            return MappingLevel(val)
        return val

    @field_validator("mapping_method", mode="before")
    @classmethod
    def _coerce_mapping_method(cls, val: object) -> object:
        if isinstance(val, MappingMethod):
            return val
        if isinstance(val, str):
            return MappingMethod(val)
        return val

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_mapping_status(cls, val: object) -> object:
        if isinstance(val, MappingStatus):
            return val
        if isinstance(val, str):
            return MappingStatus(val)
        return val

    @model_validator(mode="after")
    def _enforce_clinical_safety_invariants(self) -> Self:
        """Garantit les invariants de sécurité clinique AGENT.md §6 & §10 (Zone sensible #1)."""
        if self.mapping_level == MappingLevel.EXACT:
            if self.status != MappingStatus.VALIDATED:
                raise ValueError(
                    "Un alignement de niveau EXACT doit avoir le statut 'validé' (VAL-002)."
                )
            if not self.target_code:
                raise ValueError("Un alignement EXACT doit posséder un target_code non vide.")
            if self.omop_concept_id <= 0:
                raise ValueError("Un alignement EXACT doit posséder un omop_concept_id > 0.")

        elif self.mapping_level == MappingLevel.APPROXIMATE:
            if self.status != MappingStatus.TO_REVIEW:
                raise ValueError(
                    "INVARIANT CLINIQUE VIOLÉ : Un alignement APPROXIMATE (RapidFuzz) "
                    "ne peut JAMAIS avoir le statut 'validé'. Il doit être marqué 'à revoir'."
                )
            if not self.target_code:
                raise ValueError(
                    "Un alignement APPROXIMATE doit référencer le target_code proposé."
                )

        elif self.mapping_level == MappingLevel.MANUAL_REVIEW:
            if self.status != MappingStatus.TO_REVIEW:
                raise ValueError(
                    "INVARIANT CLINIQUE VIOLÉ : Un enregistrement MANUAL_REVIEW "
                    "ne peut JAMAIS avoir le statut 'validé'. Il doit être marqué 'à revoir'."
                )
            if self.target_code is not None:
                raise ValueError(
                    "INVARIANT CLINIQUE VIOLÉ : Un alignement sous le seuil (MANUAL_REVIEW) "
                    "ne doit JAMAIS promouvoir de target_code (attendu: None)."
                )
            if self.target_system is not None or self.target_vocabulary_id is not None:
                raise ValueError(
                    "Un enregistrement MANUAL_REVIEW ne doit pas promouvoir target_system ni target_vocabulary_id."
                )
            if self.omop_concept_id != 0 or self.standard_concept_id != 0:
                raise ValueError(
                    "Un enregistrement MANUAL_REVIEW doit avoir omop_concept_id=0 et standard_concept_id=0."
                )

        return self


class DomainMappingMetrics(BaseModel):
    """Métriques de couverture et de qualité d'alignement pour un domaine OMOP donné."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    domain: str = Field(min_length=1)
    total_terms: int = Field(ge=0)
    total_occurrences: int = Field(ge=0)
    exact_count: int = Field(ge=0)
    approximate_count: int = Field(ge=0)
    manual_review_count: int = Field(ge=0)
    mapped_count: int = Field(ge=0)
    mapping_rate_pct: float = Field(ge=0.0, le=100.0)
    exact_rate_pct: float = Field(ge=0.0, le=100.0)
    validated_count: int = Field(ge=0)
    to_review_count: int = Field(ge=0)


class TerminologyMappingReport(BaseModel):
    """Rapport global d'exécution et d'audit du pipeline d'alignement terminologique."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    generated_at: str = Field(min_length=1)
    threshold: float = Field(gt=0.0, le=100.0)
    total_terms: int = Field(ge=0)
    total_occurrences: int = Field(ge=0)
    overall_mapping_rate_pct: float = Field(ge=0.0, le=100.0)
    overall_exact_rate_pct: float = Field(ge=0.0, le=100.0)
    domains: dict[str, DomainMappingMetrics]
    audited_sample: list[TerminologyMappingRecord]
    manual_review_items: list[TerminologyMappingRecord]


class AthenaCacheResult(BaseModel):
    """Résultat de la matérialisation ou vérification du cache local OHDSI Athena (ADR D-09)."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    cache_dir: Path
    mode: str = Field(min_length=1)
    tables_written: dict[str, int]
    manifest_path: Path
    total_concepts: int = Field(ge=0)
    dry_run: bool = False

    @field_validator("cache_dir", "manifest_path", mode="before")
    @classmethod
    def _coerce_path(cls, val: object) -> object:
        if isinstance(val, Path):
            return val
        if isinstance(val, str):
            return Path(val)
        return val
