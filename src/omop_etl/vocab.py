"""Chargeur et résolveur de vocabulaires OHDSI Athena (cache local ou mock < 1 Mo ADR D-09)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

logger = logging.getLogger(__name__)

DEFAULT_ATHENA_CACHE_DIR: Path = Path("data/terminology_cache")
DEFAULT_SAMPLE_VOCAB_PATH: Path = Path("terminology/sample_vocabularies.parquet")

FHIR_SYSTEM_TO_OMOP_VOCAB: dict[str, str] = {
    "http://hl7.org/fhir/sid/icd-10": "ICD10",
    "http://snomed.info/sct": "SNOMED",
    "http://loinc.org": "LOINC",
    "http://www.whocc.no/atc": "ATC",
}

# Concepts structurels standard OHDSI Athena (Gender, Visit, Type, UCUM, Meas Value,
# Geography, Place of Service, CDM Version) garantissant la résolution intégrale
# dans vocab.concept même en mode mock hors ligne (correctif DQD-CONF-008 Étape 16).
STANDARD_STRUCTURAL_CONCEPTS: list[dict[str, Any]] = [
    {
        "concept_id": 8507,
        "concept_name": "MALE",
        "domain_id": "Gender",
        "vocabulary_id": "Gender",
        "concept_class_id": "Gender",
        "standard_concept": "S",
        "concept_code": "M",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8532,
        "concept_name": "FEMALE",
        "domain_id": "Gender",
        "vocabulary_id": "Gender",
        "concept_class_id": "Gender",
        "standard_concept": "S",
        "concept_code": "F",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 9201,
        "concept_name": "Inpatient Visit",
        "domain_id": "Visit",
        "vocabulary_id": "Visit",
        "concept_class_id": "Visit",
        "standard_concept": "S",
        "concept_code": "IP",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 9202,
        "concept_name": "Outpatient Visit",
        "domain_id": "Visit",
        "vocabulary_id": "Visit",
        "concept_class_id": "Visit",
        "standard_concept": "S",
        "concept_code": "OP",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 9203,
        "concept_name": "Emergency Room Visit",
        "domain_id": "Visit",
        "vocabulary_id": "Visit",
        "concept_class_id": "Visit",
        "standard_concept": "S",
        "concept_code": "ER",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 32817,
        "concept_name": "EHR",
        "domain_id": "Type Concept",
        "vocabulary_id": "Type Concept",
        "concept_class_id": "Type Concept",
        "standard_concept": "S",
        "concept_code": "OMOP4976890",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 32827,
        "concept_name": "EHR encounter record",
        "domain_id": "Type Concept",
        "vocabulary_id": "Type Concept",
        "concept_class_id": "Type Concept",
        "standard_concept": "S",
        "concept_code": "OMOP4976900",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 32828,
        "concept_name": "EHR episode record",
        "domain_id": "Type Concept",
        "vocabulary_id": "Type Concept",
        "concept_class_id": "Type Concept",
        "standard_concept": "S",
        "concept_code": "OMOP4976901",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 32838,
        "concept_name": "EHR prescription",
        "domain_id": "Type Concept",
        "vocabulary_id": "Type Concept",
        "concept_class_id": "Type Concept",
        "standard_concept": "S",
        "concept_code": "OMOP4976911",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 586323,
        "concept_name": "degree Celsius",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "Cel",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8876,
        "concept_name": "millimeter mercury column",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "mm[Hg]",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8541,
        "concept_name": "per minute",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "{breaths}/min",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8636,
        "concept_name": "gram per liter",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "g/L",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8512,
        "concept_name": "week",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "wk",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8588,
        "concept_name": "millimeter",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "mm",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8753,
        "concept_name": "millimole per liter",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "mmol/L",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 9529,
        "concept_name": "kilogram",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "kg",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8582,
        "concept_name": "centimeter",
        "domain_id": "Unit",
        "vocabulary_id": "UCUM",
        "concept_class_id": "Unit",
        "standard_concept": "S",
        "concept_code": "cm",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 9191,
        "concept_name": "Positive",
        "domain_id": "Meas Value",
        "vocabulary_id": "SNOMED",
        "concept_class_id": "Qualifier Value",
        "standard_concept": "S",
        "concept_code": "10828004",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 9189,
        "concept_name": "Negative",
        "domain_id": "Meas Value",
        "vocabulary_id": "SNOMED",
        "concept_class_id": "Qualifier Value",
        "standard_concept": "S",
        "concept_code": "260385009",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 4126681,
        "concept_name": "Detected",
        "domain_id": "Meas Value",
        "vocabulary_id": "SNOMED",
        "concept_class_id": "Qualifier Value",
        "standard_concept": "S",
        "concept_code": "260373001",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 4132135,
        "concept_name": "Not detected",
        "domain_id": "Meas Value",
        "vocabulary_id": "SNOMED",
        "concept_class_id": "Qualifier Value",
        "standard_concept": "S",
        "concept_code": "260415000",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 4181412,
        "concept_name": "Present",
        "domain_id": "Meas Value",
        "vocabulary_id": "SNOMED",
        "concept_class_id": "Qualifier Value",
        "standard_concept": "S",
        "concept_code": "52101004",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 45878583,
        "concept_name": "Indeterminate",
        "domain_id": "Meas Value",
        "vocabulary_id": "LOINC",
        "concept_class_id": "Answer",
        "standard_concept": "S",
        "concept_code": "LA11884-6",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 4075697,
        "concept_name": "Togo",
        "domain_id": "Geography",
        "vocabulary_id": "OMOP Extension",
        "concept_class_id": "Country",
        "standard_concept": "S",
        "concept_code": "TG",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8717,
        "concept_name": "Inpatient Hospital",
        "domain_id": "Place of Service",
        "vocabulary_id": "CMS Place of Service",
        "concept_class_id": "Place of Service",
        "standard_concept": "S",
        "concept_code": "21",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8756,
        "concept_name": "Outpatient Hospital",
        "domain_id": "Place of Service",
        "vocabulary_id": "CMS Place of Service",
        "concept_class_id": "Place of Service",
        "standard_concept": "S",
        "concept_code": "22",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8863,
        "concept_name": "Rural Health Clinic",
        "domain_id": "Place of Service",
        "vocabulary_id": "CMS Place of Service",
        "concept_class_id": "Place of Service",
        "standard_concept": "S",
        "concept_code": "72",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 8947,
        "concept_name": "Community Health Clinic",
        "domain_id": "Place of Service",
        "vocabulary_id": "CMS Place of Service",
        "concept_class_id": "Place of Service",
        "standard_concept": "S",
        "concept_code": "50",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
    {
        "concept_id": 756265,
        "concept_name": "OMOP CDM Version 5.4.0",
        "domain_id": "Metadata",
        "vocabulary_id": "CDM",
        "concept_class_id": "CDM",
        "standard_concept": "S",
        "concept_code": "CDM v5.4.0",
        "valid_start_date": "1970-01-01",
        "valid_end_date": "2099-12-31",
        "invalid_reason": None,
    },
]


@dataclass(frozen=True)
class ConceptResolution:
    """Résultat de résolution d'un code source vers les identifiants conceptuels OMOP."""

    standard_concept_id: int
    source_concept_id: int
    domain_id: str
    vocabulary_id: str
    source_code: str


class OmopVocabularyLookup:
    """Table de correspondance en mémoire pour les concepts et relations `'Maps to'` Athena."""

    def __init__(
        self,
        concepts: list[dict[str, Any]],
        relationships: list[dict[str, Any]] | None = None,
        synonyms: list[dict[str, Any]] | None = None,
    ) -> None:
        existing_ids = {int(c["concept_id"]) for c in concepts}
        merged_concepts = list(concepts)
        for struct_concept in STANDARD_STRUCTURAL_CONCEPTS:
            if int(struct_concept["concept_id"]) not in existing_ids:
                merged_concepts.append(dict(struct_concept))
                existing_ids.add(int(struct_concept["concept_id"]))

        self.concepts: list[dict[str, Any]] = merged_concepts
        self.relationships: list[dict[str, Any]] = relationships or []
        self.synonyms: list[dict[str, Any]] = synonyms or []

        self._by_id: dict[int, dict[str, Any]] = {}
        self._by_vocab_code: dict[tuple[str, str], dict[str, Any]] = {}
        self._maps_to: dict[int, int] = {}

        for row in self.concepts:
            cid = int(row["concept_id"])
            self._by_id[cid] = row
            vocab_id = str(row.get("vocabulary_id") or "").strip().upper()
            code = str(row.get("concept_code") or "").strip().upper()
            if vocab_id and code:
                self._by_vocab_code[(vocab_id, code)] = row

        for rel in self.relationships:
            if str(rel.get("relationship_id") or "") == "Maps to":
                c1 = int(rel["concept_id_1"])
                c2 = int(rel["concept_id_2"])
                self._maps_to[c1] = c2

    @classmethod
    def load(
        cls,
        vocab_dir: Path = DEFAULT_ATHENA_CACHE_DIR,
        fallback_sample: Path = DEFAULT_SAMPLE_VOCAB_PATH,
    ) -> OmopVocabularyLookup:
        """Charge les tables Athena depuis `vocab_dir` ou le mock versionné < 1 Mo (ADR D-09)."""
        v_dir = Path(vocab_dir)
        concept_path = v_dir / "concept.parquet"
        rel_path = v_dir / "concept_relationship.parquet"
        syn_path = v_dir / "concept_synonym.parquet"

        if concept_path.exists():
            concepts = pq.read_table(concept_path).to_pylist()
            relationships = pq.read_table(rel_path).to_pylist() if rel_path.exists() else []
            synonyms = pq.read_table(syn_path).to_pylist() if syn_path.exists() else []
            logger.info(
                "Vocabulaires Athena chargés depuis %s (%d concepts).", v_dir, len(concepts)
            )
            return cls(concepts=concepts, relationships=relationships, synonyms=synonyms)

        if not Path(fallback_sample).exists():
            raise FileNotFoundError(
                f"Aucun vocabulaire Athena trouvé ({concept_path} et {fallback_sample} absents)."
            )

        concepts = pq.read_table(fallback_sample).to_pylist()
        relationships = [
            {
                "concept_id_1": int(c["concept_id"]),
                "concept_id_2": int(c.get("standard_concept_id") or c["concept_id"]),
                "relationship_id": "Maps to",
                "valid_start_date": str(c.get("valid_start_date") or "1970-01-01"),
                "valid_end_date": str(c.get("valid_end_date") or "2099-12-31"),
                "invalid_reason": None,
            }
            for c in concepts
            if c.get("standard_concept_id") is not None
        ]
        logger.info(
            "Vocabulaires chargés depuis le mock versionné %s (%d concepts).",
            fallback_sample,
            len(concepts),
        )
        return cls(concepts=concepts, relationships=relationships, synonyms=[])

    def resolve_code(
        self,
        vocabulary_id: str,
        concept_code: str | None,
        fallback_domain: str = "Observation",
    ) -> ConceptResolution:
        """Résout `(vocabulary_id, concept_code)` vers le `standard_concept_id` OMOP.

        Retourne `standard_concept_id = 0` si le code est absent ou non apparié (jamais inventé).
        """
        if not concept_code or not str(concept_code).strip():
            return ConceptResolution(0, 0, fallback_domain, vocabulary_id, "")

        vocab_key = vocabulary_id.strip().upper()
        code_clean = str(concept_code).strip()
        row = self._by_vocab_code.get((vocab_key, code_clean.upper()))
        if row is None:
            return ConceptResolution(0, 0, fallback_domain, vocab_key, code_clean)

        source_cid = int(row["concept_id"])
        std_cid = self._maps_to.get(source_cid)
        if std_cid is None:
            raw_std = row.get("standard_concept_id")
            if raw_std is not None:
                std_cid = int(raw_std)
            elif row.get("standard_concept") == "S":
                std_cid = source_cid
            else:
                std_cid = 0

        target_row = self._by_id.get(std_cid, row)
        domain_id = str(target_row.get("domain_id") or fallback_domain)
        return ConceptResolution(
            standard_concept_id=std_cid,
            source_concept_id=source_cid,
            domain_id=domain_id,
            vocabulary_id=vocab_key,
            source_code=code_clean,
        )

    def resolve_codings(
        self,
        codings: list[dict[str, Any]],
        preferred_vocabs: tuple[str, ...] = ("SNOMED", "ICD10", "LOINC", "ATC"),
        fallback_domain: str = "Observation",
    ) -> ConceptResolution:
        """Résout une liste de `Coding` FHIR selon un ordre de priorité des vocabulaires."""
        by_vocab: dict[str, str] = {}
        for coding in codings:
            if not isinstance(coding, dict):
                continue
            sys_uri = str(coding.get("system") or "")
            code = str(coding.get("code") or "").strip()
            vocab_id = FHIR_SYSTEM_TO_OMOP_VOCAB.get(sys_uri)
            if vocab_id and code and vocab_id not in by_vocab:
                by_vocab[vocab_id] = code

        # 1. Essayer de trouver un concept standard > 0 dans l'ordre de priorité
        source_fallback: ConceptResolution | None = None
        for vocab_id in preferred_vocabs:
            code = by_vocab.get(vocab_id)
            if not code:
                continue
            res = self.resolve_code(vocab_id, code, fallback_domain=fallback_domain)
            if res.standard_concept_id > 0:
                # Si un code source ICD10 existe en plus du SNOMED, conserver source_concept_id ICD10 si utile
                if vocab_id == "SNOMED" and "ICD10" in by_vocab:
                    icd_res = self.resolve_code("ICD10", by_vocab["ICD10"], fallback_domain)
                    if icd_res.source_concept_id > 0:
                        return ConceptResolution(
                            standard_concept_id=res.standard_concept_id,
                            source_concept_id=icd_res.source_concept_id,
                            domain_id=res.domain_id,
                            vocabulary_id="ICD10",
                            source_code=icd_res.source_code,
                        )
                return res
            if source_fallback is None:
                source_fallback = res

        if source_fallback is not None:
            return source_fallback

        # Aucun vocabulaire international reconnu : concept 0 en conservant le premier code source
        first_code = ""
        for coding in codings:
            if isinstance(coding, dict) and coding.get("code"):
                first_code = str(coding["code"])
                break
        return ConceptResolution(0, 0, fallback_domain, "LOCAL", first_code)
