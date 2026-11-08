"""Tests E2E de l'Étape 10 : Terminologies, Alignement 3 Niveaux, Cache Athena et ConceptMaps FHIR R4.

Conforme aux spécifications d'ORIGINAL_REQUEST.md, PROJECT.md, AGENT.md (§6, §7, §10, §13),
ADR D-09 et VAL-002.

Couvre les 4 Tiers de test :
- Tier 1 : Couverture fonctionnelle nominale (Schémas Pydantic v2 stricts, DuckDB Store,
           Cache Athena hors-ligne, Alignement Exact Niveau 1, ConceptMaps & ValueSets FHIR R4).
- Tier 2 : Cas limites, bornes et invariants de sécurité clinique (extra="forbid", strict=True,
           frozen=True, interdiction stricte de promotion sous le seuil RapidFuzz,
           obligation du statut 'à revoir' pour tout alignement APPROXIMATE ou MANUAL_REVIEW).
- Tier 3 : Interactions combinatoires (Archive ZIP Athena synthétique + vérification SHA-256,
           lots mixtes Exact/RapidFuzz/ManualReview, filtrage par domaine et variation de seuil).
- Tier 4 : Scénarios réels de bout en bout sur `data/canonical/*.parquet` et
           `terminology/sample_vocabularies.parquet`, idempotence UUID v5 et validation `fhir.resources`.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fhir.resources.R4B.conceptmap import ConceptMap
from fhir.resources.R4B.valueset import ValueSet
from pydantic import ValidationError

VOCAB_PARQUET_PATH = Path("terminology/sample_vocabularies.parquet")
CANONICAL_DIR = Path("data/canonical")
IS_STRICT = os.environ.get("STRICT_E2E") == "1"


# ==============================================================================
# HELPERS DE TESTABILITÉ PROGRESSIVE (MODE NORMAL vs STRICT_E2E=1)
# ==============================================================================


def _fail_or_skip(message: str) -> Any:
    """Échoue en mode STRICT_E2E=1 ou skippe proprement en mode progressif."""
    if IS_STRICT:
        pytest.fail(f"[STRICT_E2E] {message}")
    pytest.skip(f"[Mode progressif] {message}")


def _require_schemas() -> Any:
    """Importe `src.terminology.schemas` ou skippe si non encore implémenté."""
    try:
        import src.terminology.schemas as schemas_mod
    except (ImportError, ModuleNotFoundError) as exc:
        _fail_or_skip(f"Module src.terminology.schemas non disponible : {exc}")
    required_symbols = [
        "MappingLevel",
        "MappingMethod",
        "MappingStatus",
        "TerminologyMappingRecord",
        "DomainMappingMetrics",
        "TerminologyMappingReport",
        "AthenaCacheResult",
    ]
    for sym in required_symbols:
        if not hasattr(schemas_mod, sym):
            _fail_or_skip(f"Symbole {sym} manquant dans src.terminology.schemas")
    return schemas_mod


def _require_athena() -> Any:
    """Importe `src.terminology.athena` ou skippe si non encore implémenté."""
    try:
        import src.terminology.athena as athena_mod
    except (ImportError, ModuleNotFoundError) as exc:
        _fail_or_skip(f"Module src.terminology.athena non disponible : {exc}")
    for sym in ("TerminologyDuckDBStore", "fetch_athena_vocabularies", "validate_athena_cache"):
        if not hasattr(athena_mod, sym):
            _fail_or_skip(f"Symbole {sym} manquant dans src.terminology.athena")
    return athena_mod


def _require_mapper() -> Any:
    """Importe `src.terminology.mapper` ou skippe si non encore implémenté."""
    try:
        import src.terminology.mapper as mapper_mod
    except (ImportError, ModuleNotFoundError) as exc:
        _fail_or_skip(f"Module src.terminology.mapper non disponible : {exc}")
    for sym in ("TerminologyMapper", "run_terminology_mapping_pipeline"):
        if not hasattr(mapper_mod, sym):
            _fail_or_skip(f"Symbole {sym} manquant dans src.terminology.mapper")
    return mapper_mod


def _require_fhir_exports() -> Any:
    """Importe `src.terminology.fhir_exports` ou skippe si non encore implémenté."""
    try:
        import src.terminology.fhir_exports as fhir_mod
    except (ImportError, ModuleNotFoundError) as exc:
        _fail_or_skip(f"Module src.terminology.fhir_exports non disponible : {exc}")
    for sym in (
        "build_fhir_concept_maps",
        "build_fhir_value_sets_fr",
        "export_terminology_fhir_resources",
    ):
        if not hasattr(fhir_mod, sym):
            _fail_or_skip(f"Symbole {sym} manquant dans src.terminology.fhir_exports")
    return fhir_mod


def _valid_exact_record_kwargs(schemas_mod: Any) -> dict[str, Any]:
    """Construit un dictionnaire nominal valide pour `TerminologyMappingRecord` (EXACT)."""
    return {
        "mapping_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "Condition:ICD10:B50.9")),
        "domain": "Condition",
        "pathology_group": "Malaria",
        "source_system": "http://hl7.org/fhir/sid/icd-10",
        "source_code": "B50.9",
        "source_term": "Paludisme à Plasmodium falciparum",
        "normalized_source_term": "paludisme a plasmodium falciparum",
        "target_system": "http://hl7.org/fhir/sid/icd-10",
        "target_vocabulary_id": "ICD10",
        "target_code": "B50.9",
        "target_display": "Plasmodium falciparum malaria",
        "target_display_fr": "Paludisme à Plasmodium falciparum",
        "omop_concept_id": 4158563,
        "standard_concept_id": 435308,
        "mapping_level": schemas_mod.MappingLevel.EXACT,
        "mapping_method": schemas_mod.MappingMethod.EXACT_CODE,
        "similarity_score": 100.0,
        "threshold_applied": 85.0,
        "status": schemas_mod.MappingStatus.VALIDATED,
        "review_reason": None,
        "candidate_code": "B50.9",
        "candidate_display_fr": "Paludisme à Plasmodium falciparum",
        "occurrence_count": 42,
    }


# ==============================================================================
# 1. SCHÉMAS PYDANTIC V2 & ÉNUMÉRATIONS TERMINOLOGIQUES (TIERS 1 & 2)
# ==============================================================================


def test_t1_mapping_level_strenum_values() -> None:
    """T1.1: Vérifie les valeurs exactes de l'énumération MappingLevel."""
    schemas = _require_schemas()
    assert schemas.MappingLevel.EXACT == "EXACT"
    assert schemas.MappingLevel.APPROXIMATE == "APPROXIMATE"
    assert schemas.MappingLevel.MANUAL_REVIEW == "MANUAL_REVIEW"
    assert set(schemas.MappingLevel) == {"EXACT", "APPROXIMATE", "MANUAL_REVIEW"}


def test_t1_mapping_method_strenum_values() -> None:
    """T1.2: Vérifie les valeurs exactes de l'énumération MappingMethod."""
    schemas = _require_schemas()
    assert schemas.MappingMethod.EXACT_CODE == "EXACT_CODE"
    assert schemas.MappingMethod.EXACT_TERM == "EXACT_TERM"
    assert schemas.MappingMethod.APPROXIMATE_RAPIDFUZZ == "APPROXIMATE_RAPIDFUZZ"
    assert schemas.MappingMethod.MANUAL_REVIEW == "MANUAL_REVIEW"


def test_t1_mapping_status_strenum_french_values() -> None:
    """T1.3: Vérifie les statuts réglementaires français 'validé' et 'à revoir'."""
    schemas = _require_schemas()
    assert schemas.MappingStatus.VALIDATED == "validé"
    assert schemas.MappingStatus.TO_REVIEW == "à revoir"
    assert set(schemas.MappingStatus) == {"validé", "à revoir"}


def test_t1_package_reexports_in_terminology_init() -> None:
    """T1.4: Vérifie que `src.terminology` ré-exporte les classes et fonctions publiques de l'Étape 10."""
    _require_schemas()
    _require_athena()
    _require_mapper()
    _require_fhir_exports()
    import src.terminology as term_pkg

    expected_exports = [
        "MappingLevel",
        "MappingMethod",
        "MappingStatus",
        "TerminologyMappingRecord",
        "DomainMappingMetrics",
        "TerminologyMappingReport",
        "AthenaCacheResult",
        "TerminologyDuckDBStore",
        "fetch_athena_vocabularies",
        "validate_athena_cache",
        "TerminologyMapper",
        "run_terminology_mapping_pipeline",
        "build_fhir_concept_maps",
        "build_fhir_value_sets_fr",
        "export_terminology_fhir_resources",
    ]
    for sym in expected_exports:
        if not hasattr(term_pkg, sym):
            _fail_or_skip(f"Symbole {sym} non ré-exporté dans src/terminology/__init__.py")


def test_t1_terminology_mapping_record_exact_valid() -> None:
    """T1.5: Instanciation nominale d'un TerminologyMappingRecord de niveau EXACT."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    rec = schemas.TerminologyMappingRecord(**kwargs)
    assert rec.domain == "Condition"
    assert rec.target_code == "B50.9"
    assert rec.mapping_level == schemas.MappingLevel.EXACT
    assert rec.status == schemas.MappingStatus.VALIDATED
    assert rec.similarity_score == 100.0
    assert rec.omop_concept_id == 4158563
    assert rec.standard_concept_id == 435308


def test_t1_terminology_mapping_record_approximate_valid() -> None:
    """T1.6: Instanciation nominale d'un TerminologyMappingRecord de niveau APPROXIMATE ('à revoir')."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs.update(
        {
            "source_code": "",
            "source_term": "Paludisme a Plasmodium falciparumm",
            "normalized_source_term": "paludisme a plasmodium falciparumm",
            "mapping_level": schemas.MappingLevel.APPROXIMATE,
            "mapping_method": schemas.MappingMethod.APPROXIMATE_RAPIDFUZZ,
            "similarity_score": 94.2,
            "status": schemas.MappingStatus.TO_REVIEW,
            "review_reason": "Alignement approché RapidFuzz (94.2% >= 85.0%) — validation clinique requise",
        }
    )
    rec = schemas.TerminologyMappingRecord(**kwargs)
    assert rec.mapping_level == schemas.MappingLevel.APPROXIMATE
    assert rec.mapping_method == schemas.MappingMethod.APPROXIMATE_RAPIDFUZZ
    assert rec.status == schemas.MappingStatus.TO_REVIEW
    assert rec.target_code == "B50.9"


def test_t1_terminology_mapping_record_manual_review_valid() -> None:
    """T1.7: Instanciation nominale d'un TerminologyMappingRecord de niveau MANUAL_REVIEW."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs.update(
        {
            "pathology_group": None,
            "source_code": "LOCAL-999",
            "source_term": "Syndrome mystérieux idiopathique X99",
            "normalized_source_term": "syndrome mysterieux idiopathique x99",
            "target_system": None,
            "target_vocabulary_id": None,
            "target_code": None,
            "target_display": None,
            "target_display_fr": None,
            "omop_concept_id": 0,
            "standard_concept_id": 0,
            "mapping_level": schemas.MappingLevel.MANUAL_REVIEW,
            "mapping_method": schemas.MappingMethod.MANUAL_REVIEW,
            "similarity_score": 32.5,
            "status": schemas.MappingStatus.TO_REVIEW,
            "review_reason": "Score RapidFuzz (32.5%) inférieur au seuil (85.0%)",
            "candidate_code": "B54",
            "candidate_display_fr": "Paludisme sans précision",
        }
    )
    rec = schemas.TerminologyMappingRecord(**kwargs)
    assert rec.mapping_level == schemas.MappingLevel.MANUAL_REVIEW
    assert rec.target_code is None
    assert rec.omop_concept_id == 0
    assert rec.standard_concept_id == 0
    assert rec.status == schemas.MappingStatus.TO_REVIEW
    assert rec.candidate_code == "B54"


def test_t2_terminology_mapping_record_extra_forbid() -> None:
    """T2.1: Rejet strict des champs supplémentaires non déclarés (`extra='forbid'`)."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs["unexpected_extra_field"] = "forbidden"
    with pytest.raises(ValidationError):
        schemas.TerminologyMappingRecord(**kwargs)


def test_t2_terminology_mapping_record_frozen_immutability() -> None:
    """T2.2: Garantie d'immuabilité (`frozen=True`) sur TerminologyMappingRecord."""
    schemas = _require_schemas()
    rec = schemas.TerminologyMappingRecord(**_valid_exact_record_kwargs(schemas))
    with pytest.raises((ValidationError, TypeError)):
        rec.target_code = "B54"  # type: ignore[misc]


def test_t2_terminology_mapping_record_strict_types_no_coercion() -> None:
    """T2.3: Rejet de la coercition implicite de types (`strict=True`)."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs["omop_concept_id"] = "4158563"  # chaîne au lieu d'int
    with pytest.raises(ValidationError):
        schemas.TerminologyMappingRecord(**kwargs)


@pytest.mark.parametrize("invalid_score", [-0.1, -50.0, 100.01, 150.0])
def test_t2_terminology_mapping_record_similarity_score_bounds(invalid_score: float) -> None:
    """T2.4: Rejet des scores de similarité hors de l'intervalle [0.0, 100.0]."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs["similarity_score"] = invalid_score
    with pytest.raises(ValidationError):
        schemas.TerminologyMappingRecord(**kwargs)


def test_t2_terminology_mapping_record_approximate_cannot_be_validated() -> None:
    """T2.5: INVARIANT CRITIQUE — Un alignement APPROXIMATE ne peut JAMAIS avoir le statut 'validé'."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs.update(
        {
            "mapping_level": schemas.MappingLevel.APPROXIMATE,
            "mapping_method": schemas.MappingMethod.APPROXIMATE_RAPIDFUZZ,
            "similarity_score": 92.0,
            "status": schemas.MappingStatus.VALIDATED,  # INTERDIT pour APPROXIMATE !
        }
    )
    with pytest.raises(ValidationError):
        schemas.TerminologyMappingRecord(**kwargs)


def test_t2_terminology_mapping_record_manual_review_cannot_have_target_code() -> None:
    """T2.6: INVARIANT CRITIQUE — Un enregistrement MANUAL_REVIEW ne peut JAMAIS promouvoir un target_code."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs.update(
        {
            "mapping_level": schemas.MappingLevel.MANUAL_REVIEW,
            "mapping_method": schemas.MappingMethod.MANUAL_REVIEW,
            "similarity_score": 60.0,
            "status": schemas.MappingStatus.TO_REVIEW,
            "target_code": "B50.9",  # INTERDIT si MANUAL_REVIEW !
            "omop_concept_id": 0,
            "standard_concept_id": 0,
        }
    )
    with pytest.raises(ValidationError):
        schemas.TerminologyMappingRecord(**kwargs)


def test_t2_terminology_mapping_record_manual_review_cannot_be_validated() -> None:
    """T2.7: INVARIANT CRITIQUE — Un enregistrement MANUAL_REVIEW ne peut JAMAIS avoir le statut 'validé'."""
    schemas = _require_schemas()
    kwargs = _valid_exact_record_kwargs(schemas)
    kwargs.update(
        {
            "mapping_level": schemas.MappingLevel.MANUAL_REVIEW,
            "mapping_method": schemas.MappingMethod.MANUAL_REVIEW,
            "target_system": None,
            "target_vocabulary_id": None,
            "target_code": None,
            "target_display": None,
            "target_display_fr": None,
            "omop_concept_id": 0,
            "standard_concept_id": 0,
            "similarity_score": 40.0,
            "status": schemas.MappingStatus.VALIDATED,  # INTERDIT !
        }
    )
    with pytest.raises(ValidationError):
        schemas.TerminologyMappingRecord(**kwargs)


def test_t1_domain_mapping_metrics_and_report_models() -> None:
    """T1.8: Validation des modèles DomainMappingMetrics, TerminologyMappingReport et AthenaCacheResult."""
    schemas = _require_schemas()
    rec = schemas.TerminologyMappingRecord(**_valid_exact_record_kwargs(schemas))
    metrics = schemas.DomainMappingMetrics(
        domain="Condition",
        total_terms=10,
        total_occurrences=100,
        exact_count=8,
        approximate_count=1,
        manual_review_count=1,
        mapped_count=9,
        mapping_rate_pct=90.0,
        exact_rate_pct=80.0,
        validated_count=8,
        to_review_count=2,
    )
    report = schemas.TerminologyMappingReport(
        generated_at="2026-11-08T00:00:00Z",
        threshold=85.0,
        total_terms=10,
        total_occurrences=100,
        overall_mapping_rate_pct=90.0,
        overall_exact_rate_pct=80.0,
        domains={"Condition": metrics},
        audited_sample=[rec],
        manual_review_items=[],
    )
    assert report.overall_mapping_rate_pct == 90.0
    assert report.domains["Condition"].mapped_count == 9

    cache_res = schemas.AthenaCacheResult(
        cache_dir=Path("data/terminology_cache"),
        mode="offline_mock",
        tables_written={"concept": 81, "concept_synonym": 162, "concept_relationship": 81},
        manifest_path=Path("data/terminology_cache/athena_cache_manifest.json"),
        total_concepts=81,
        dry_run=False,
    )
    assert cache_res.total_concepts == 81
    assert not cache_res.dry_run


# ==============================================================================
# 2. GESTIONNAIRE DUCKDB & CACHE ATHENA HORS-LIGNE (`src/terminology/athena.py`)
# ==============================================================================


def test_t1_duckdb_store_query_all_concepts() -> None:
    """T1.9: TerminologyDuckDBStore charge les concepts du mock Parquet dans DuckDB."""
    athena = _require_athena()
    store = athena.TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    df = store.query_concepts()
    assert isinstance(df, pd.DataFrame)
    assert len(df) >= 80
    for col in ("concept_id", "concept_code", "concept_name", "french_name", "vocabulary_id"):
        assert col in df.columns


def test_t1_duckdb_store_query_filtered_by_domain_and_vocabulary() -> None:
    """T1.10: Filtrage par domain_id et vocabulary_id dans TerminologyDuckDBStore."""
    athena = _require_athena()
    store = athena.TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)

    cond_df = store.query_concepts(domain_id="Condition")
    assert not cond_df.empty
    assert set(cond_df["domain_id"].unique()) == {"Condition"}

    loinc_df = store.query_concepts(vocabulary_id="LOINC")
    assert not loinc_df.empty
    assert set(loinc_df["vocabulary_id"].unique()) == {"LOINC"}

    atc_drug_df = store.query_concepts(domain_id="Drug", vocabulary_id="ATC")
    assert not atc_drug_df.empty
    assert set(atc_drug_df["vocabulary_id"].unique()) == {"ATC"}


@pytest.mark.parametrize(
    ("code", "vocab", "expected_fr_substring"),
    [
        ("B50.9", "ICD10", "Paludisme"),
        ("J18.9", "ICD10", "Pneumopathie"),
        ("8310-5", "LOINC", "Température"),
        ("8480-6", "LOINC", "systolique"),
        ("P01BF01", "ATC", "Artéméther"),
        ("J05AR13", "ATC", "Lamivudine"),
    ],
)
def test_t1_duckdb_store_lookup_exact_code(
    code: str, vocab: str, expected_fr_substring: str
) -> None:
    """T1.11: Recherche déterministe par code exact dans TerminologyDuckDBStore."""
    athena = _require_athena()
    store = athena.TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    hit = store.lookup_exact_code(code, vocabulary_id=vocab)
    assert hit is not None, f"Code {code} ({vocab}) introuvable dans DuckDB store"
    assert hit["concept_code"] == code
    assert expected_fr_substring.lower() in str(hit.get("french_name", "")).lower()


def test_t2_duckdb_store_lookup_unknown_code_returns_none() -> None:
    """T2.8: Recherche d'un code inexistant retourne None sans lever d'exception."""
    athena = _require_athena()
    store = athena.TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    assert store.lookup_exact_code("UNKNOWN-CODE-99999") is None
    assert store.lookup_exact_code("") is None


@pytest.mark.parametrize(
    ("term", "domain", "expected_code"),
    [
        ("Paludisme à Plasmodium falciparum", "Condition", "B50.9"),
        ("paludisme a plasmodium falciparum", "Condition", "B50.9"),
        ("Température corporelle", "Measurement", "8310-5"),
        ("Artéméther et luméfantrine (ACT)", "Drug", "P01BF01"),
    ],
)
def test_t1_duckdb_store_lookup_exact_term(term: str, domain: str, expected_code: str) -> None:
    """T1.12: Recherche exacte par terme français ou synonyme normalisé dans DuckDB."""
    athena = _require_athena()
    store = athena.TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    hit = store.lookup_exact_term(term, domain_id=domain)
    assert hit is not None, f"Terme '{term}' ({domain}) introuvable"
    assert hit["concept_code"] == expected_code


def test_t1_duckdb_store_get_domain_candidates() -> None:
    """T1.13: Récupération des candidats d'un domaine pour l'alignement RapidFuzz."""
    athena = _require_athena()
    store = athena.TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    candidates = store.get_domain_candidates("Condition")
    assert isinstance(candidates, list)
    assert len(candidates) >= 15
    first = candidates[0]
    assert "concept_code" in first
    assert "french_name" in first


def test_t2_duckdb_store_missing_vocab_file_raises(tmp_path: Path) -> None:
    """T2.9: TerminologyDuckDBStore lève FileNotFoundError si le fichier Parquet est absent."""
    athena = _require_athena()
    missing_path = tmp_path / "does_not_exist.parquet"
    with pytest.raises(FileNotFoundError):
        athena.TerminologyDuckDBStore(vocab_path=missing_path)


def test_t1_fetch_athena_vocabularies_offline_materialization(tmp_path: Path) -> None:
    """T1.14: Matérialisation hors-ligne du cache Athena (ADR D-09) et validation SHA-256."""
    athena = _require_athena()
    cache_dir = tmp_path / "terminology_cache"
    result = athena.fetch_athena_vocabularies(
        cache_dir=cache_dir,
        vocab_path=VOCAB_PARQUET_PATH,
        dry_run=False,
    )
    assert result.cache_dir == cache_dir
    assert not result.dry_run
    assert result.total_concepts >= 80
    assert (cache_dir / "concept.parquet").exists()
    assert (cache_dir / "concept_synonym.parquet").exists()
    assert (cache_dir / "concept_relationship.parquet").exists()
    assert (cache_dir / "athena_cache_manifest.json").exists()

    errors = athena.validate_athena_cache(cache_dir)
    assert errors == [], f"Cache Athena fraîchement généré invalide : {errors}"


def test_t2_fetch_athena_vocabularies_dry_run_writes_nothing(tmp_path: Path) -> None:
    """T2.10: En mode dry_run=True, fetch_athena_vocabularies n'écrit aucun fichier sur disque."""
    athena = _require_athena()
    cache_dir = tmp_path / "dry_run_cache"
    result = athena.fetch_athena_vocabularies(
        cache_dir=cache_dir,
        vocab_path=VOCAB_PARQUET_PATH,
        dry_run=True,
    )
    assert result.dry_run is True
    assert result.total_concepts >= 80
    assert not (cache_dir / "concept.parquet").exists()


def test_t2_validate_athena_cache_detects_missing_or_corrupted_files(tmp_path: Path) -> None:
    """T2.11: validate_athena_cache détecte un dossier absent ou une empreinte SHA-256 altérée."""
    athena = _require_athena()
    missing_dir = tmp_path / "nonexistent_cache"
    errs_missing = athena.validate_athena_cache(missing_dir)
    assert len(errs_missing) > 0

    cache_dir = tmp_path / "corrupted_cache"
    athena.fetch_athena_vocabularies(cache_dir=cache_dir, vocab_path=VOCAB_PARQUET_PATH)
    manifest_path = cache_dir / "athena_cache_manifest.json"
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if "files" in manifest_data and "concept.parquet" in manifest_data["files"]:
        manifest_data["files"]["concept.parquet"]["sha256"] = "0" * 64
    elif "sha256" in manifest_data:
        manifest_data["sha256"]["concept.parquet"] = "0" * 64
    else:
        # Altère directement le fichier Parquet
        (cache_dir / "concept.parquet").write_bytes(b"corrupted_parquet_bytes")
    manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")
    (cache_dir / "concept.parquet").write_bytes(b"corrupted_parquet_bytes")

    errs_corrupt = athena.validate_athena_cache(cache_dir)
    assert len(errs_corrupt) > 0


def test_t3_fetch_athena_from_synthetic_zip_archive(tmp_path: Path) -> None:
    """T3.1: Ingestion d'une archive ZIP Athena locale synthétique (CONCEPT.csv) vers Parquet."""
    athena = _require_athena()
    zip_path = tmp_path / "athena_bundle.zip"
    concept_csv = (
        "concept_id\tconcept_name\tfrench_name\tdomain_id\tvocabulary_id\t"
        "concept_class_id\tstandard_concept\tconcept_code\tvalid_start_date\t"
        "valid_end_date\tinvalid_reason\tpathology_group\tstandard_concept_id\n"
        "4158563\tPlasmodium falciparum malaria\tPaludisme à Plasmodium falciparum\t"
        "Condition\tICD10\tICD10 Hierarchy\t\tB50.9\t1970-01-01\t2099-12-31\t\tMalaria\t435308\n"
        "3020891\tBody temperature\tTempérature corporelle\t"
        "Measurement\tLOINC\tClinical Observation\tS\t8310-5\t1970-01-01\t2099-12-31\t\tMalaria\t3020891\n"
    )
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CONCEPT.csv", concept_csv)

    cache_dir = tmp_path / "zip_cache"
    res = athena.fetch_athena_vocabularies(
        cache_dir=cache_dir,
        archive_path=zip_path,
        vocab_path=VOCAB_PARQUET_PATH,
    )
    assert res.total_concepts >= 2
    assert (cache_dir / "concept.parquet").exists()
    assert athena.validate_athena_cache(cache_dir) == []


# ==============================================================================
# 3. MOTEUR D'ALIGNEMENT À 3 NIVEAUX (`src/terminology/mapper.py`)
# ==============================================================================


@pytest.mark.parametrize(
    ("domain", "source_code", "source_term", "expected_vocab", "expected_target_code"),
    [
        ("Condition", "B50.9", "Paludisme à Plasmodium falciparum", "ICD10", "B50.9"),
        ("Condition", "J18.9", "Pneumopathie aiguë sans précision", "ICD10", "J18.9"),
        ("Condition", "A09", "Gastro-entérite et colite d'origine infectieuse", "ICD10", "A09"),
        ("Condition", "B20", "Maladie par le VIH", "ICD10", "B20"),
        ("Condition", "A15.0", "Tuberculose pulmonaire", "ICD10", "A15.0"),
        ("Condition", "I10", "Hypertension essentielle (primitive)", "ICD10", "I10"),
        ("Condition", "E11.9", "Diabète sucré de type 2 sans complication", "ICD10", "E11.9"),
        ("Condition", "Z34.0", "Surveillance d'une première grossesse normale", "ICD10", "Z34.0"),
        ("Condition", "E43", "Malnutrition protéino-énergétique grave", "ICD10", "E43"),
        ("Measurement", "8310-5", "Température corporelle", "LOINC", "8310-5"),
        ("Measurement", "8480-6", "Pression artérielle systolique", "LOINC", "8480-6"),
        ("Measurement", "29463-7", "Poids corporel", "LOINC", "29463-7"),
        ("Drug", "P01BF01", "Artéméther et luméfantrine (ACT)", "ATC", "P01BF01"),
        ("Drug", "J05AR13", "Lamivudine, ténofovir disoproxil et dolutégravir", "ATC", "J05AR13"),
        ("Drug", "A10BA02", "Metformine", "ATC", "A10BA02"),
    ],
)
def test_t1_mapper_level1_exact_code_across_all_priority_pathologies(
    domain: str,
    source_code: str,
    source_term: str,
    expected_vocab: str,
    expected_target_code: str,
) -> None:
    """T1.15: Alignement Niveau 1 (EXACT_CODE) sur les 9 pathologies prioritaires, LOINC et ATC."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)

    rec = mapper.map_term(
        source_term=source_term,
        domain=domain,
        source_code=source_code,
    )
    assert rec.mapping_level == schemas.MappingLevel.EXACT
    assert rec.mapping_method == schemas.MappingMethod.EXACT_CODE
    assert rec.similarity_score == 100.0
    assert rec.status == schemas.MappingStatus.VALIDATED
    assert rec.target_code == expected_target_code
    assert rec.target_vocabulary_id == expected_vocab
    assert rec.omop_concept_id > 0
    assert rec.standard_concept_id > 0


@pytest.mark.parametrize(
    ("domain", "source_term", "expected_code"),
    [
        ("Condition", "Paludisme à Plasmodium falciparum", "B50.9"),
        ("Condition", "paludisme a plasmodium falciparum sans complication", "B50.9"),
        ("Condition", "Hypertension artérielle essentielle", "I10"),
        ("Measurement", "Température corporelle", "8310-5"),
        ("Measurement", "Pression artérielle systolique", "8480-6"),
        ("Drug", "Artéméther et luméfantrine (ACT)", "P01BF01"),
    ],
)
def test_t1_mapper_level1_exact_term_without_source_code(
    domain: str, source_term: str, expected_code: str
) -> None:
    """T1.16: Alignement Niveau 1 (EXACT_TERM) par libellé français exact ou synonyme officiel."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)

    rec = mapper.map_term(source_term=source_term, domain=domain, source_code=None)
    assert rec.mapping_level == schemas.MappingLevel.EXACT
    assert rec.mapping_method in (
        schemas.MappingMethod.EXACT_TERM,
        schemas.MappingMethod.EXACT_CODE,
    )
    assert rec.similarity_score == 100.0
    assert rec.status == schemas.MappingStatus.VALIDATED
    assert rec.target_code == expected_code


@pytest.mark.parametrize(
    ("domain", "typo_term", "expected_code"),
    [
        ("Condition", "Paludisme a Plasmodium falciparumm", "B50.9"),
        ("Condition", "Pneumopathie aigue sans precision patient", "J18.9"),
        ("Condition", "Diabete sucre de type 2 sans complications", "E11.9"),
        ("Measurement", "Temperature corporelle patient", "8310-5"),
        ("Drug", "Artemether et lumefantrine ACT comprimes", "P01BF01"),
    ],
)
def test_t1_mapper_level2_approximate_rapidfuzz_mandatory_to_review(
    domain: str, typo_term: str, expected_code: str
) -> None:
    """T1.17: Alignement Niveau 2 (APPROXIMATE_RAPIDFUZZ) — score >= 85% mais statut OBLIGATOIRE 'à revoir'."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=80.0)

    rec = mapper.map_term(source_term=typo_term, domain=domain, source_code=None)
    assert rec.mapping_level == schemas.MappingLevel.APPROXIMATE
    assert rec.mapping_method == schemas.MappingMethod.APPROXIMATE_RAPIDFUZZ
    assert 80.0 <= rec.similarity_score < 100.0
    assert rec.target_code == expected_code
    assert rec.omop_concept_id > 0
    # RÈGLE D'OR AGENT.md §6 & §10 : Jamais 'validé' automatiquement sur RapidFuzz approché !
    assert rec.status == schemas.MappingStatus.TO_REVIEW
    assert rec.review_reason is not None and len(rec.review_reason) > 0


@pytest.mark.parametrize(
    ("domain", "unknown_term"),
    [
        ("Condition", "Syndrome mystérieux idiopathique X99"),
        ("Condition", "Douleur atypique non classée"),
        ("Condition", "Affection cosmique indéterminée ZZZ"),
        ("Measurement", "Dosage quantique subatomique inconnu"),
        ("Drug", "Élixir alchimique expérimental 404"),
    ],
)
def test_t2_mapper_level3_manual_review_strict_no_promotion_below_threshold(
    domain: str, unknown_term: str
) -> None:
    """T2.12: INTERDICTION ABSOLUE de promouvoir un alignement sous le seuil (MANUAL_REVIEW)."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)

    rec = mapper.map_term(source_term=unknown_term, domain=domain, source_code=None)
    assert rec.mapping_level == schemas.MappingLevel.MANUAL_REVIEW
    assert rec.mapping_method == schemas.MappingMethod.MANUAL_REVIEW
    assert rec.similarity_score < 85.0
    assert rec.target_code is None
    assert rec.target_system is None
    assert rec.target_vocabulary_id is None
    assert rec.omop_concept_id == 0
    assert rec.standard_concept_id == 0
    assert rec.status == schemas.MappingStatus.TO_REVIEW
    assert rec.review_reason is not None and len(rec.review_reason) > 0


def test_t2_mapper_empty_or_whitespace_term_routes_to_manual_review() -> None:
    """T2.13: Un libellé vide ou composé d'espaces sans code valide est orienté en MANUAL_REVIEW."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)

    rec = mapper.map_term(source_term="   ", domain="Condition", source_code=None)
    assert rec.mapping_level == schemas.MappingLevel.MANUAL_REVIEW
    assert rec.target_code is None
    assert rec.omop_concept_id == 0
    assert rec.status == schemas.MappingStatus.TO_REVIEW


def test_t2_mapper_high_threshold_demotes_approximate_to_manual_review() -> None:
    """T2.14: Un seuil élevé (99.5%) rétrograde un terme approché (~92%) en MANUAL_REVIEW sans target_code."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    strict_mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=99.5)

    rec = strict_mapper.map_term(
        source_term="Pneumopathie aigue sans precision patient",
        domain="Condition",
        source_code=None,
    )
    assert rec.mapping_level == schemas.MappingLevel.MANUAL_REVIEW
    assert rec.target_code is None
    assert rec.omop_concept_id == 0
    assert rec.status == schemas.MappingStatus.TO_REVIEW
    assert rec.candidate_code is not None


def test_t2_mapper_invalid_threshold_raises_value_error() -> None:
    """T2.15: Un seuil hors de (0.0, 100.0] lève ValueError à l'initialisation de TerminologyMapper."""
    mapper_mod = _require_mapper()
    with pytest.raises(ValueError):
        mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=0.0)
    with pytest.raises(ValueError):
        mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=105.0)


def test_t1_mapper_deterministic_uuid5_idempotence() -> None:
    """T1.18: Deux appels identiques à map_term produisent exactement le même mapping_id UUID v5."""
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)

    r1 = mapper.map_term(
        "Paludisme à Plasmodium falciparum", domain="Condition", source_code="B50.9"
    )
    r2 = mapper.map_term(
        "Paludisme à Plasmodium falciparum", domain="Condition", source_code="B50.9"
    )
    assert r1.mapping_id == r2.mapping_id
    parsed_uuid = uuid.UUID(r1.mapping_id)
    assert parsed_uuid.version == 5


def test_t3_mapper_map_batch_mixed_levels() -> None:
    """T3.2: map_batch traite un lot mixte (Exact, RapidFuzz, ManualReview) en préservant les invariants."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()
    mapper = mapper_mod.TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)

    batch = [
        {
            "source_term": "Paludisme à Plasmodium falciparum",
            "domain": "Condition",
            "source_code": "B50.9",
            "occurrence_count": 120,
        },
        {
            "source_term": "Paludisme a Plasmodium falciparumm",
            "domain": "Condition",
            "source_code": None,
            "occurrence_count": 5,
        },
        {
            "source_term": "Syndrome mystérieux idiopathique X99",
            "domain": "Condition",
            "source_code": None,
            "occurrence_count": 2,
        },
    ]
    results = mapper.map_batch(batch)
    assert len(results) == 3
    assert results[0].mapping_level == schemas.MappingLevel.EXACT
    assert results[0].status == schemas.MappingStatus.VALIDATED
    assert results[1].mapping_level == schemas.MappingLevel.APPROXIMATE
    assert results[1].status == schemas.MappingStatus.TO_REVIEW
    assert results[2].mapping_level == schemas.MappingLevel.MANUAL_REVIEW
    assert results[2].status == schemas.MappingStatus.TO_REVIEW
    assert results[2].target_code is None


# ==============================================================================
# 4. EXPORTS FHIR R4 CONCEPTMAP & VALUESET EN FRANÇAIS (`src/terminology/fhir_exports.py`)
# ==============================================================================


def test_t1_build_fhir_concept_maps_structure_and_fhir_validation() -> None:
    """T1.19: build_fhir_concept_maps génère au moins 4 ConceptMaps R4 valides selon `fhir.resources`."""
    fhir_mod = _require_fhir_exports()
    concept_maps = fhir_mod.build_fhir_concept_maps(vocab_path=VOCAB_PARQUET_PATH)
    assert isinstance(concept_maps, dict)
    assert len(concept_maps) >= 4

    expected_keys = {
        "cm-togo-local-to-icd10",
        "cm-togo-icd10-to-snomed",
        "cm-togo-local-to-loinc",
        "cm-togo-local-to-atc",
    }
    assert expected_keys.issubset(set(concept_maps.keys()))

    valid_equivalences = {
        "relatedto",
        "equivalent",
        "equal",
        "wider",
        "subsumes",
        "narrower",
        "specializes",
        "inexact",
        "unmatched",
        "disjoint",
    }

    for cm_name, cm_dict in concept_maps.items():
        assert cm_dict["resourceType"] == "ConceptMap", f"resourceType invalide pour {cm_name}"
        assert cm_dict["status"] == "active"
        assert cm_dict["url"].startswith("http://interop-sante.gouv.tg/fhir/ConceptMap/")
        # Validation officielle HL7 FHIR R4B via fhir.resources
        validated_cm = ConceptMap.model_validate(cm_dict)
        assert validated_cm.id is not None
        assert len(validated_cm.group) >= 1
        for grp in cm_dict["group"]:
            assert len(grp["element"]) >= 1
            for elem in grp["element"]:
                for tgt in elem.get("target", []):
                    assert tgt["equivalence"] in valid_equivalences


def test_t1_build_fhir_value_sets_fr_structure_and_french_labels() -> None:
    """T1.20: build_fhir_value_sets_fr génère au moins 5 ValueSets R4 en français (`fr-TG`) validés."""
    fhir_mod = _require_fhir_exports()
    value_sets = fhir_mod.build_fhir_value_sets_fr(vocab_path=VOCAB_PARQUET_PATH)
    assert isinstance(value_sets, dict)
    assert len(value_sets) >= 5

    expected_vs = {
        "vs-togo-priority-conditions-fr",
        "vs-togo-vital-signs-lab-fr",
        "vs-togo-essential-medications-fr",
        "vs-togo-pev-vaccines-fr",
        "vs-togo-facility-categories-fr",
    }
    assert expected_vs.issubset(set(value_sets.keys()))

    for vs_name, vs_dict in value_sets.items():
        assert vs_dict["resourceType"] == "ValueSet", f"resourceType invalide pour {vs_name}"
        assert vs_dict["language"] == "fr-TG", f"Langue fr-TG attendue pour {vs_name}"
        assert vs_dict["status"] == "active"
        assert vs_dict["url"].startswith("http://interop-sante.gouv.tg/fhir/")
        # Validation officielle HL7 FHIR R4B via fhir.resources
        validated_vs = ValueSet.model_validate(vs_dict)
        assert validated_vs.id is not None
        assert validated_vs.compose is not None
        assert len(validated_vs.compose.include) >= 1


def test_t3_export_terminology_fhir_resources_writes_valid_json_files(tmp_path: Path) -> None:
    """T3.3: export_terminology_fhir_resources écrit les fichiers JSON ConceptMap et ValueSet sur disque."""
    fhir_mod = _require_fhir_exports()
    cm_dir = tmp_path / "conceptmaps"
    vs_dir = tmp_path / "valuesets"

    exported = fhir_mod.export_terminology_fhir_resources(
        output_dir=cm_dir,
        valuesets_dir=vs_dir,
        vocab_path=VOCAB_PARQUET_PATH,
        dry_run=False,
    )
    assert "concept_maps" in exported
    assert "value_sets" in exported
    assert len(exported["concept_maps"]) >= 4
    assert len(exported["value_sets"]) >= 5

    for p in exported["concept_maps"]:
        assert p.exists()
        payload = json.loads(p.read_text(encoding="utf-8"))
        ConceptMap.model_validate(payload)

    for p in exported["value_sets"]:
        assert p.exists()
        payload = json.loads(p.read_text(encoding="utf-8"))
        ValueSet.model_validate(payload)


def test_t2_export_terminology_fhir_resources_dry_run_no_disk_write(tmp_path: Path) -> None:
    """T2.16: export_terminology_fhir_resources avec dry_run=True n'écrit aucun fichier JSON."""
    fhir_mod = _require_fhir_exports()
    cm_dir = tmp_path / "cm_dry"
    vs_dir = tmp_path / "vs_dry"

    exported = fhir_mod.export_terminology_fhir_resources(
        output_dir=cm_dir,
        valuesets_dir=vs_dir,
        vocab_path=VOCAB_PARQUET_PATH,
        dry_run=True,
    )
    assert len(exported["concept_maps"]) >= 4
    assert len(exported["value_sets"]) >= 5
    assert not cm_dir.exists() or list(cm_dir.glob("*.json")) == []


def test_t4_fhir_concept_maps_and_valuesets_deterministic_idempotence() -> None:
    """T4.1: Deux générations successives de ConceptMaps et ValueSets produisent les mêmes UUID v5."""
    fhir_mod = _require_fhir_exports()
    cm1 = fhir_mod.build_fhir_concept_maps(vocab_path=VOCAB_PARQUET_PATH)
    cm2 = fhir_mod.build_fhir_concept_maps(vocab_path=VOCAB_PARQUET_PATH)
    for k in cm1:
        assert cm1[k]["id"] == cm2[k]["id"]
        assert uuid.UUID(cm1[k]["id"]).version == 5

    vs1 = fhir_mod.build_fhir_value_sets_fr(vocab_path=VOCAB_PARQUET_PATH)
    vs2 = fhir_mod.build_fhir_value_sets_fr(vocab_path=VOCAB_PARQUET_PATH)
    for k in vs1:
        assert vs1[k]["id"] == vs2[k]["id"]
        assert uuid.UUID(vs1[k]["id"]).version == 5


# ==============================================================================
# 5. PIPELINE D'ALIGNEMENT COMPLET SUR LE LAKEHOUSE CANONIQUE (TIERS 3 & 4)
# ==============================================================================


def test_t4_run_terminology_mapping_pipeline_end_to_end(tmp_path: Path) -> None:
    """T4.2: Exécution E2E de run_terminology_mapping_pipeline sur data/canonical/*.parquet."""
    schemas = _require_schemas()
    mapper_mod = _require_mapper()

    output_parquet = tmp_path / "terminology_mappings.parquet"
    report_dir = tmp_path / "reports"

    report = mapper_mod.run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=output_parquet,
        report_dir=report_dir,
        threshold=85.0,
        dry_run=False,
    )
    assert isinstance(report, schemas.TerminologyMappingReport)
    assert report.total_terms >= 20
    assert report.total_occurrences >= 1000
    assert report.overall_mapping_rate_pct >= 80.0
    assert len(report.audited_sample) >= 5
    assert len(report.manual_review_items) >= 1

    # Vérifie les fichiers générés
    assert output_parquet.exists()
    assert (report_dir / "terminology_mapping_report.md").exists()
    assert (report_dir / "terminology_mapping_report.json").exists()

    # Relit le Parquet et valide 100% des lignes via Pydantic v2 strict
    df = pd.read_parquet(output_parquet)
    assert len(df) == report.total_terms
    for _, row in df.iterrows():
        row_dict = {k: (None if pd.isna(v) else v) for k, v in row.to_dict().items()}
        rec = schemas.TerminologyMappingRecord.model_validate(row_dict)
        if rec.mapping_level == schemas.MappingLevel.MANUAL_REVIEW:
            assert rec.target_code is None
            assert rec.omop_concept_id == 0
            assert rec.status == schemas.MappingStatus.TO_REVIEW
        elif rec.mapping_level == schemas.MappingLevel.APPROXIMATE:
            assert rec.status == schemas.MappingStatus.TO_REVIEW
        elif rec.mapping_level == schemas.MappingLevel.EXACT:
            assert rec.status == schemas.MappingStatus.VALIDATED


def test_t3_run_terminology_mapping_pipeline_domain_filter(tmp_path: Path) -> None:
    """T3.4: Filtrage par domaine (`domain_filter='Condition'`) dans run_terminology_mapping_pipeline."""
    mapper_mod = _require_mapper()
    output_parquet = tmp_path / "cond_mappings.parquet"
    report_dir = tmp_path / "cond_reports"

    report = mapper_mod.run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=output_parquet,
        report_dir=report_dir,
        threshold=85.0,
        domain_filter="Condition",
        dry_run=False,
    )
    assert "Condition" in report.domains
    assert set(report.domains.keys()) == {"Condition"}


def test_t2_run_terminology_mapping_pipeline_dry_run(tmp_path: Path) -> None:
    """T2.17: En mode dry_run=True, run_terminology_mapping_pipeline n'écrit aucun fichier."""
    mapper_mod = _require_mapper()
    output_parquet = tmp_path / "dry_mappings.parquet"
    report_dir = tmp_path / "dry_reports"

    report = mapper_mod.run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=output_parquet,
        report_dir=report_dir,
        threshold=85.0,
        dry_run=True,
    )
    assert report.total_terms >= 20
    assert not output_parquet.exists()
    assert not (report_dir / "terminology_mapping_report.md").exists()


def test_t4_pipeline_idempotence_on_canonical_lakehouse(tmp_path: Path) -> None:
    """T4.3: Deux exécutions successives du pipeline terminologique produisent les mêmes résultats."""
    mapper_mod = _require_mapper()
    out1 = tmp_path / "run1.parquet"
    out2 = tmp_path / "run2.parquet"

    r1 = mapper_mod.run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=out1,
        report_dir=tmp_path / "rep1",
        threshold=85.0,
    )
    r2 = mapper_mod.run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=out2,
        report_dir=tmp_path / "rep2",
        threshold=85.0,
    )
    assert r1.total_terms == r2.total_terms
    assert r1.overall_mapping_rate_pct == r2.overall_mapping_rate_pct
    df1 = pd.read_parquet(out1)
    df2 = pd.read_parquet(out2)
    assert list(df1["mapping_id"]) == list(df2["mapping_id"])
    assert (
        hashlib.sha256(out1.read_bytes()).hexdigest()
        == hashlib.sha256(out2.read_bytes()).hexdigest()
    )
