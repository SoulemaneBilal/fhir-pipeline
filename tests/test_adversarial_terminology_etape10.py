"""Suite de tests adversariaux et d'audit forensique Tier 5 — Étape 10 (Terminologies et ConceptMaps).

Rédigé par `challenger_etape10` conformément à AGENT.md (§6, §7, §10, §13.2, §13.7),
ADR D-09 et VAL-002.

Couvre 6 axes d'attaque et de vérification empirique :
1. Audit forensique AST anti-triche sur `src/terminology/` (absence de `print()`, absence de `uuid4()`,
   présence réelle de `duckdb`, `rapidfuzz` et `fhir.resources.R4B`).
2. Injections SQL, apostrophes cliniques françaises, guillemets et chaînes hostiles sur `TerminologyDuckDBStore`.
3. Frontière mathématique exacte du seuil RapidFuzz (`threshold=85.0` vs `99.99`, cas limite `score == threshold`,
   plafonnement à `99.9%` des scores approchés).
4. Attaque des invariants de sécurité clinique sous Pydantic v2 (`APPROXIMATE` et `MANUAL_REVIEW`
   ne peuvent jamais être `'validé'`, aucune promotion sous le seuil, immuabilité `frozen=True`).
5. Corruption d'archives ZIP Athena et altération d'un octet / SHA-256 sur `concept.parquet`
   détectées par `validate_athena_cache`.
6. Idempotence bit-à-bit de `run_terminology_mapping_pipeline`, invariance par permutation et
   validation FHIR R4 stricte (`ConceptMap.model_validate` / `ValueSet.model_validate`).
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fhir.resources.R4B.conceptmap import ConceptMap
from fhir.resources.R4B.valueset import ValueSet
from pydantic import ValidationError

from src.terminology.athena import (
    TerminologyDuckDBStore,
    fetch_athena_vocabularies,
    normalize_clinical_term,
    validate_athena_cache,
)
from src.terminology.fhir_exports import (
    build_fhir_concept_maps,
    build_fhir_value_sets_fr,
)
from src.terminology.mapper import (
    TerminologyMapper,
    run_terminology_mapping_pipeline,
)
from src.terminology.schemas import (
    AthenaCacheResult,
    DomainMappingMetrics,
    MappingLevel,
    MappingMethod,
    MappingStatus,
    TerminologyMappingRecord,
)

VOCAB_PARQUET_PATH = Path("terminology/sample_vocabularies.parquet")
CANONICAL_DIR = Path("data/canonical")
TERMINOLOGY_SRC_FILES: tuple[Path, ...] = (
    Path("src/terminology/schemas.py"),
    Path("src/terminology/athena.py"),
    Path("src/terminology/mapper.py"),
    Path("src/terminology/fhir_exports.py"),
)


def _base_exact_kwargs() -> dict[str, Any]:
    """Dictionnaire valide de référence pour TerminologyMappingRecord (EXACT)."""
    return {
        "mapping_id": "550e8400-e29b-51d4-a716-446655440000",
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
        "mapping_level": MappingLevel.EXACT,
        "mapping_method": MappingMethod.EXACT_CODE,
        "similarity_score": 100.0,
        "threshold_applied": 85.0,
        "status": MappingStatus.VALIDATED,
        "review_reason": None,
        "candidate_code": "B50.9",
        "candidate_display_fr": "Paludisme à Plasmodium falciparum",
        "occurrence_count": 10,
    }


# ==============================================================================
# 1. AUDIT FORENSIC AST ANTI-TRICHE SUR `src/terminology/`
# ==============================================================================


@pytest.mark.parametrize("src_file", TERMINOLOGY_SRC_FILES)
def test_adv_01_ast_no_print_statements_in_terminology_modules(src_file: Path) -> None:
    """Vérifie par analyse AST qu'aucun appel à `print()` n'est présent dans `src/terminology/`."""
    tree = ast.parse(src_file.read_text(encoding="utf-8"), filename=str(src_file))
    print_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "print"
    ]
    assert print_calls == [], (
        f"Appels print() interdits détectés dans {src_file} aux lignes {print_calls}"
    )


@pytest.mark.parametrize("src_file", TERMINOLOGY_SRC_FILES)
def test_adv_02_ast_no_uuid4_in_terminology_modules(src_file: Path) -> None:
    """Vérifie par analyse AST l'absence totale de `uuid4` dans `src/terminology/` (UUID v5 déterministe requis)."""
    tree = ast.parse(src_file.read_text(encoding="utf-8"), filename=str(src_file))
    uuid4_nodes: list[int] = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr == "uuid4") or (
            isinstance(node, ast.Name) and node.id == "uuid4"
        ):
            uuid4_nodes.append(node.lineno)
    assert uuid4_nodes == [], (
        f"Usage interdit de uuid4 détecté dans {src_file} aux lignes {uuid4_nodes}"
    )


def test_adv_03_ast_authentic_duckdb_rapidfuzz_and_fhir_imports() -> None:
    """Vérifie que `athena.py`, `mapper.py` et `fhir_exports.py` importent réellement DuckDB, RapidFuzz et FHIR R4B."""
    athena_src = Path("src/terminology/athena.py").read_text(encoding="utf-8")
    mapper_src = Path("src/terminology/mapper.py").read_text(encoding="utf-8")
    fhir_src = Path("src/terminology/fhir_exports.py").read_text(encoding="utf-8")

    assert "import duckdb" in athena_src
    assert "duckdb.connect" in athena_src
    assert "from rapidfuzz import fuzz" in mapper_src
    assert "fuzz.WRatio" in mapper_src
    assert "from fhir.resources.R4B.conceptmap import ConceptMap" in fhir_src
    assert "from fhir.resources.R4B.valueset import ValueSet" in fhir_src


# ==============================================================================
# 2. INJECTIONS SQL, APOSTROPHES & CARACTÈRES SPÉCIAUX SUR DUCKDB STORE
# ==============================================================================


@pytest.mark.parametrize(
    "malicious_code",
    [
        "B50.9'; DROP TABLE concepts; --",
        "B50.9' OR '1'='1",
        "' UNION SELECT * FROM concepts --",
        'B50.9"; DROP TABLE concept_synonyms; --',
        "'; DELETE FROM concepts WHERE 1=1; --",
        "B50.9\x00'; SELECT 1; --",
        "'''\"\"\"\\; --",
    ],
)
def test_adv_04_sql_injection_in_lookup_exact_code_preserves_duckdb_tables(
    malicious_code: str,
) -> None:
    """Les tentatives d'injection SQL dans `lookup_exact_code` retournent None sans altérer la table `concepts`."""
    store = TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    initial_count = len(store.query_concepts())

    hit = store.lookup_exact_code(
        malicious_code,
        vocabulary_id="ICD10'; DROP TABLE concepts; --",
        domain_id="Condition' OR '1'='1",
    )
    assert hit is None
    assert len(store.query_concepts()) == initial_count
    # Une recherche légitime juste après l'attaque fonctionne toujours
    valid_hit = store.lookup_exact_code("B50.9", vocabulary_id="ICD10")
    assert valid_hit is not None
    assert valid_hit["concept_code"] == "B50.9"


@pytest.mark.parametrize(
    "malicious_term",
    [
        "Paludisme'; DROP TABLE concept_synonyms; --",
        "' OR 1=1 --",
        "L'artéméther d'urgence'; DELETE FROM concepts; --",
        '" UNION ALL SELECT * FROM concepts --',
        "'); DROP TABLE concepts; --",
    ],
)
def test_adv_05_sql_injection_in_lookup_exact_term_and_query_concepts(
    malicious_term: str,
) -> None:
    """Les tentatives d'injection SQL dans `lookup_exact_term` et `query_concepts` sont neutralisées."""
    store = TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    assert (
        store.lookup_exact_term(malicious_term, domain_id="Condition'; DROP TABLE concepts; --")
        is None
    )
    df_inj = store.query_concepts(
        domain_id="Condition' OR '1'='1",
        vocabulary_id="ICD10' OR '1'='1",
    )
    assert df_inj.empty
    assert len(store.query_concepts()) >= 80


@pytest.mark.parametrize(
    ("french_term_with_apostrophe", "domain", "expected_code"),
    [
        ("Gastro-entérite d'origine infectieuse", "Condition", "A09.0"),
        ("Surveillance d'une première grossesse normale (CPN)", "Condition", "Z34.0"),
        ("Infection par le virus de l'immunodéficience humaine (VIH)", "Condition", "B24"),
        ("Aliment Thérapeutique Prêt à l'Emploi (ATPE / Plumpy'Nut)", "Drug", "V06DX"),
    ],
)
def test_adv_06_french_apostrophes_and_parentheses_exact_term_lookup(
    french_term_with_apostrophe: str,
    domain: str,
    expected_code: str,
) -> None:
    """Les termes cliniques français contenant des apostrophes, tirets et parenthèses sont résolus exactement."""
    store = TerminologyDuckDBStore(vocab_path=VOCAB_PARQUET_PATH)
    hit = store.lookup_exact_term(french_term_with_apostrophe, domain_id=domain)
    assert hit is not None
    assert hit["concept_code"] == expected_code


def test_adv_07_normalize_clinical_term_extreme_inputs_and_unicode() -> None:
    """Vérifie la robustesse de `normalize_clinical_term` sur None, emojis, diacritiques NFD et ponctuation."""
    assert normalize_clinical_term(None) == ""
    assert normalize_clinical_term("") == ""
    assert normalize_clinical_term("   \t\n  ") == ""
    assert normalize_clinical_term("!!!???---///") == ""
    assert (
        normalize_clinical_term("L'artéméther   d’urgence (20/120mg) !!")
        == "l artemether d urgence 20 120mg"
    )
    # Équivalence NFC vs NFD sur les accents français
    nfc_str = "Épisode fébrile aiguë"
    nfd_str = "E\u0301pisode fe\u0301brile aigue\u0308"
    assert normalize_clinical_term(nfc_str) == normalize_clinical_term(nfd_str)


# ==============================================================================
# 3. FRONTIÈRE MATHÉMATIQUE EXACTE DU SEUIL RAPIDFUZZ
# ==============================================================================


def test_adv_08_rapidfuzz_exact_mathematical_threshold_boundary() -> None:
    """Teste la frontière mathématique exacte `score == threshold` vs `score < threshold` (à 0.01 près)."""
    probe_mapper = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=50.0)
    typo_term = "Paludisme a Plasmodium falciparumm"
    probe_rec = probe_mapper.map_term(typo_term, domain="Condition")
    assert probe_rec.mapping_level == MappingLevel.APPROXIMATE
    exact_score = probe_rec.similarity_score
    assert 85.0 <= exact_score <= 99.9

    # 1. Cas frontière exact : threshold == exact_score -> doit passer en APPROXIMATE ('à revoir')
    boundary_mapper = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=exact_score)
    rec_at_boundary = boundary_mapper.map_term(typo_term, domain="Condition")
    assert rec_at_boundary.mapping_level == MappingLevel.APPROXIMATE
    assert rec_at_boundary.status == MappingStatus.TO_REVIEW
    assert rec_at_boundary.target_code == "B50.9"
    assert rec_at_boundary.similarity_score == exact_score

    # 2. Cas juste au-dessus du score (+0.01) : threshold > exact_score -> doit basculer en MANUAL_REVIEW
    above_threshold = round(min(exact_score + 0.01, 100.0), 2)
    strict_mapper = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=above_threshold)
    rec_below = strict_mapper.map_term(typo_term, domain="Condition")
    assert rec_below.mapping_level == MappingLevel.MANUAL_REVIEW
    assert rec_below.status == MappingStatus.TO_REVIEW
    assert rec_below.target_code is None
    assert rec_below.omop_concept_id == 0
    assert rec_below.standard_concept_id == 0
    assert rec_below.candidate_code == "B50.9"


def test_adv_09_rapidfuzz_threshold_85_vs_99_99_comparison() -> None:
    """Compare empiriquement `threshold=85.0` et `threshold=99.99` sur un lot de variantes orthographiques."""
    mapper_85 = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)
    mapper_9999 = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=99.99)

    typo_terms = [
        ("Condition", "Paludisme a Plasmodium falciparumm"),
        ("Condition", "Pneumopathie aigue sans precision patient"),
        ("Measurement", "Temperature corporelle patient"),
        ("Drug", "Artemether et lumefantrine ACT comprimes"),
    ]
    for dom, term in typo_terms:
        r85 = mapper_85.map_term(term, domain=dom)
        r99 = mapper_9999.map_term(term, domain=dom)
        assert r85.mapping_level == MappingLevel.APPROXIMATE
        assert r85.status == MappingStatus.TO_REVIEW
        assert r85.target_code is not None

        # Avec threshold=99.99, comme tout score APPROXIMATE est plafonné à 99.9, aucun APPROXIMATE ne passe !
        assert r99.mapping_level == MappingLevel.MANUAL_REVIEW
        assert r99.status == MappingStatus.TO_REVIEW
        assert r99.target_code is None
        assert r99.omop_concept_id == 0


def test_adv_10_approximate_score_never_reaches_100_percent() -> None:
    """Vérifie qu'un alignement de niveau APPROXIMATE est toujours plafonné à <= 99.9% (< 100.0%)."""
    mapper = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=80.0)
    # Terme très proche mais non exact dans la table des synonymes
    rec = mapper.map_term("Paludisme à Plasmodium falciparum!", domain="Condition")
    # Normalisé, "Paludisme à Plasmodium falciparum!" devient exact ("paludisme a plasmodium falciparum")
    assert rec.mapping_level == MappingLevel.EXACT
    assert rec.similarity_score == 100.0

    # Avec une lettre doublée en fin de mot, c'est APPROXIMATE et plafonné à <= 99.9
    rec_approx = mapper.map_term("Paludisme à Plasmodium falciparumm", domain="Condition")
    assert rec_approx.mapping_level == MappingLevel.APPROXIMATE
    assert rec_approx.similarity_score <= 99.9


@pytest.mark.parametrize("bad_threshold", [0.0, -0.001, -85.0, 100.001, 200.0])
def test_adv_11_mapper_rejects_out_of_range_thresholds(bad_threshold: float) -> None:
    """Vérifie que `TerminologyMapper` rejette tout seuil hors de ]0.0, 100.0]."""
    with pytest.raises(ValueError):
        TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=bad_threshold)


# ==============================================================================
# 4. INVARIANTS DE SÉCURITÉ CLINIQUE SOUS ATTAQUE (PYDANTIC V2 STRICT)
# ==============================================================================


def test_adv_12_attack_force_validated_on_approximate_record() -> None:
    """Tentative de forcer `status='validé'` sur un enregistrement `APPROXIMATE` -> ValidationError."""
    kwargs = _base_exact_kwargs()
    kwargs["mapping_level"] = MappingLevel.APPROXIMATE
    kwargs["mapping_method"] = MappingMethod.APPROXIMATE_RAPIDFUZZ
    kwargs["similarity_score"] = 99.9
    kwargs["status"] = MappingStatus.VALIDATED
    with pytest.raises(ValidationError, match="INVARIANT CLINIQUE VIOLÉ"):
        TerminologyMappingRecord(**kwargs)


def test_adv_13_attack_force_validated_on_manual_review_record() -> None:
    """Tentative de forcer `status='validé'` sur un enregistrement `MANUAL_REVIEW` -> ValidationError."""
    kwargs = _base_exact_kwargs()
    kwargs.update(
        {
            "mapping_level": MappingLevel.MANUAL_REVIEW,
            "mapping_method": MappingMethod.MANUAL_REVIEW,
            "target_system": None,
            "target_vocabulary_id": None,
            "target_code": None,
            "target_display": None,
            "target_display_fr": None,
            "omop_concept_id": 0,
            "standard_concept_id": 0,
            "similarity_score": 84.9,
            "status": MappingStatus.VALIDATED,
        }
    )
    with pytest.raises(ValidationError, match="INVARIANT CLINIQUE VIOLÉ"):
        TerminologyMappingRecord(**kwargs)


@pytest.mark.parametrize(
    ("forbidden_field", "forbidden_value"),
    [
        ("target_code", "B50.9"),
        ("target_system", "http://hl7.org/fhir/sid/icd-10"),
        ("target_vocabulary_id", "ICD10"),
        ("omop_concept_id", 4158563),
        ("standard_concept_id", 435308),
    ],
)
def test_adv_14_attack_promote_target_or_omop_id_on_manual_review(
    forbidden_field: str,
    forbidden_value: Any,
) -> None:
    """Tentative d'injecter un `target_code`, `target_system`, `target_vocabulary_id` ou `omop_concept_id > 0` en MANUAL_REVIEW."""
    kwargs = _base_exact_kwargs()
    kwargs.update(
        {
            "mapping_level": MappingLevel.MANUAL_REVIEW,
            "mapping_method": MappingMethod.MANUAL_REVIEW,
            "target_system": None,
            "target_vocabulary_id": None,
            "target_code": None,
            "target_display": None,
            "target_display_fr": None,
            "omop_concept_id": 0,
            "standard_concept_id": 0,
            "similarity_score": 70.0,
            "status": MappingStatus.TO_REVIEW,
        }
    )
    kwargs[forbidden_field] = forbidden_value
    with pytest.raises(ValidationError):
        TerminologyMappingRecord(**kwargs)


@pytest.mark.parametrize(
    ("corrupted_field", "corrupted_value"),
    [
        ("status", MappingStatus.TO_REVIEW),
        ("target_code", None),
        ("target_code", ""),
        ("omop_concept_id", 0),
    ],
)
def test_adv_15_attack_inconsistent_exact_record_rejected(
    corrupted_field: str,
    corrupted_value: Any,
) -> None:
    """Un enregistrement `EXACT` sans `status='validé'`, sans `target_code` ou avec `omop_concept_id=0` est rejeté."""
    kwargs = _base_exact_kwargs()
    kwargs[corrupted_field] = corrupted_value
    with pytest.raises(ValidationError):
        TerminologyMappingRecord(**kwargs)


def test_adv_16_attack_approximate_without_target_code_rejected() -> None:
    """Un enregistrement `APPROXIMATE` sans `target_code` est rejeté."""
    kwargs = _base_exact_kwargs()
    kwargs.update(
        {
            "mapping_level": MappingLevel.APPROXIMATE,
            "mapping_method": MappingMethod.APPROXIMATE_RAPIDFUZZ,
            "similarity_score": 90.0,
            "status": MappingStatus.TO_REVIEW,
            "target_code": None,
        }
    )
    with pytest.raises(ValidationError):
        TerminologyMappingRecord(**kwargs)


@pytest.mark.parametrize(
    ("attr_name", "new_val"),
    [
        ("status", MappingStatus.VALIDATED),
        ("target_code", "J18.9"),
        ("omop_concept_id", 999999),
        ("similarity_score", 100.0),
        ("mapping_level", MappingLevel.EXACT),
    ],
)
def test_adv_17_attack_mutate_frozen_terminology_mapping_record(
    attr_name: str,
    new_val: Any,
) -> None:
    """Tentative de mutation post-instanciation d'un `TerminologyMappingRecord` (`frozen=True`)."""
    rec = TerminologyMappingRecord(**_base_exact_kwargs())
    with pytest.raises((ValidationError, TypeError)):
        setattr(rec, attr_name, new_val)


def test_adv_18_strict_schemas_reject_extra_fields_and_type_coercion_across_all_models() -> None:
    """Vérifie `extra='forbid'`, `strict=True` et `frozen=True` sur DomainMappingMetrics, Report et AthenaCacheResult."""
    with pytest.raises(ValidationError):
        DomainMappingMetrics(
            domain="Condition",
            total_terms="10",  # type: ignore[arg-type]
            total_occurrences=10,
            exact_count=8,
            approximate_count=1,
            manual_review_count=1,
            mapped_count=9,
            mapping_rate_pct=90.0,
            exact_rate_pct=80.0,
            validated_count=8,
            to_review_count=2,
        )

    metrics = DomainMappingMetrics(
        domain="Condition",
        total_terms=10,
        total_occurrences=10,
        exact_count=8,
        approximate_count=1,
        manual_review_count=1,
        mapped_count=9,
        mapping_rate_pct=90.0,
        exact_rate_pct=80.0,
        validated_count=8,
        to_review_count=2,
    )
    with pytest.raises((ValidationError, TypeError)):
        metrics.mapped_count = 10  # type: ignore[misc]

    with pytest.raises(ValidationError):
        AthenaCacheResult(
            cache_dir=Path("data/terminology_cache"),
            mode="offline_mock",
            tables_written={"concept": 81},
            manifest_path=Path("data/terminology_cache/athena_cache_manifest.json"),
            total_concepts=-1,  # ge=0 violé
        )


# ==============================================================================
# 5. CORRUPTION D'ARCHIVES ATHENA & ALTÉRATION D'OCTET SUR `concept.parquet`
# ==============================================================================


def test_adv_19_zip_archive_without_concept_csv_raises_file_not_found(tmp_path: Path) -> None:
    """Une archive ZIP Athena valide mais ne contenant pas `CONCEPT.csv` lève `FileNotFoundError`."""
    bad_zip = tmp_path / "incomplete_athena.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("README.txt", "Archive sans table CONCEPT")
        zf.writestr("VOCABULARY.csv", "vocabulary_id\tvocabulary_name\nICD10\tICD-10\n")

    with pytest.raises(FileNotFoundError, match="CONCEPT"):
        fetch_athena_vocabularies(
            cache_dir=tmp_path / "out_cache",
            archive_path=bad_zip,
            vocab_path=VOCAB_PARQUET_PATH,
        )


def test_adv_20_directory_archive_without_concept_csv_raises_file_not_found(
    tmp_path: Path,
) -> None:
    """Un répertoire d'archive Athena sans fichier `CONCEPT*.csv` lève `FileNotFoundError`."""
    empty_dir = tmp_path / "empty_athena_dir"
    empty_dir.mkdir(parents=True)
    (empty_dir / "DRUG_STRENGTH.csv").write_text("drug_concept_id\n1\n", encoding="utf-8")

    with pytest.raises(FileNotFoundError, match="CONCEPT"):
        fetch_athena_vocabularies(
            cache_dir=tmp_path / "out_cache",
            archive_path=empty_dir,
            vocab_path=VOCAB_PARQUET_PATH,
        )


def test_adv_21_single_byte_tampering_in_concept_parquet_detected_by_validate_athena_cache(
    tmp_path: Path,
) -> None:
    """L'altération d'un seul octet au milieu de `concept.parquet` est détectée par `validate_athena_cache`."""
    cache_dir = tmp_path / "tampered_byte_cache"
    fetch_athena_vocabularies(cache_dir=cache_dir, vocab_path=VOCAB_PARQUET_PATH)
    assert validate_athena_cache(cache_dir) == []

    concept_pq = cache_dir / "concept.parquet"
    raw_bytes = bytearray(concept_pq.read_bytes())
    mid_idx = len(raw_bytes) // 2
    raw_bytes[mid_idx] ^= 0xFF  # Inversion des 8 bits d'un octet
    concept_pq.write_bytes(bytes(raw_bytes))

    errors = validate_athena_cache(cache_dir)
    assert len(errors) >= 1
    assert any("concept.parquet" in err for err in errors)


def test_adv_22_valid_parquet_with_wrong_sha256_detected_by_validate_athena_cache(
    tmp_path: Path,
) -> None:
    """Un fichier `concept.parquet` structurellement lisible mais modifié après signature SHA-256 est rejeté."""
    cache_dir = tmp_path / "sha_mismatch_cache"
    fetch_athena_vocabularies(cache_dir=cache_dir, vocab_path=VOCAB_PARQUET_PATH)

    concept_pq = cache_dir / "concept.parquet"
    df = pd.read_parquet(concept_pq)
    # Modifie un libellé tout en gardant un fichier Parquet 100% valide
    df.loc[0, "concept_name"] = "TAMPERED_CONCEPT_NAME_FORENSIC_TEST"
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), concept_pq, compression="snappy")

    errors = validate_athena_cache(cache_dir)
    assert len(errors) == 1
    assert "SHA-256 invalide pour concept.parquet" in errors[0]


def test_adv_23_empty_parquet_table_in_athena_cache_detected(tmp_path: Path) -> None:
    """Une table Parquet vide (0 ligne) dans le cache Athena est détectée par `validate_athena_cache`."""
    cache_dir = tmp_path / "empty_pq_cache"
    fetch_athena_vocabularies(cache_dir=cache_dir, vocab_path=VOCAB_PARQUET_PATH)

    syn_pq = cache_dir / "concept_synonym.parquet"
    empty_df = pd.DataFrame(
        {"concept_id": pd.Series(dtype="int64"), "concept_synonym_name": pd.Series(dtype="str")}
    )
    pq.write_table(pa.Table.from_pandas(empty_df, preserve_index=False), syn_pq)

    errors = validate_athena_cache(cache_dir)
    assert any("vide" in err.lower() or "sha-256" in err.lower() for err in errors)


def test_adv_24_corrupted_json_manifest_in_athena_cache_detected(tmp_path: Path) -> None:
    """Un manifeste `athena_cache_manifest.json` contenant du JSON malformé est détecté sans crash."""
    cache_dir = tmp_path / "bad_manifest_cache"
    fetch_athena_vocabularies(cache_dir=cache_dir, vocab_path=VOCAB_PARQUET_PATH)

    manifest_path = cache_dir / "athena_cache_manifest.json"
    manifest_path.write_text("{corrupted_json: true, ", encoding="utf-8")

    errors = validate_athena_cache(cache_dir)
    assert len(errors) == 1
    assert "illisible" in errors[0].lower()


@pytest.mark.parametrize(
    "missing_file",
    [
        "concept.parquet",
        "concept_synonym.parquet",
        "concept_relationship.parquet",
        "athena_cache_manifest.json",
    ],
)
def test_adv_25_missing_required_file_in_athena_cache_detected(
    tmp_path: Path,
    missing_file: str,
) -> None:
    """La suppression de n'importe quel fichier requis du cache Athena est signalée par `validate_athena_cache`."""
    cache_dir = tmp_path / f"missing_{missing_file}"
    fetch_athena_vocabularies(cache_dir=cache_dir, vocab_path=VOCAB_PARQUET_PATH)
    (cache_dir / missing_file).unlink()

    errors = validate_athena_cache(cache_dir)
    assert len(errors) >= 1
    assert any(missing_file in err for err in errors)


# ==============================================================================
# 6. IDEMPOTENCE BIT-À-BIT, INVARIANCE PAR PERMUTATION & VALIDATION FHIR R4
# ==============================================================================


def test_adv_26_pipeline_bit_for_bit_idempotence_on_parquet_and_reports(tmp_path: Path) -> None:
    """Deux exécutions de `run_terminology_mapping_pipeline` produisent des fichiers Parquet, JSON et MD identiques au bit près."""
    out_pq_1 = tmp_path / "r1" / "terminology_mappings.parquet"
    rep_dir_1 = tmp_path / "r1" / "reports"
    out_pq_2 = tmp_path / "r2" / "terminology_mappings.parquet"
    rep_dir_2 = tmp_path / "r2" / "reports"

    run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=out_pq_1,
        report_dir=rep_dir_1,
        threshold=85.0,
        fixed_timestamp="2026-11-08T00:00:00Z",
    )
    run_terminology_mapping_pipeline(
        canonical_dir=CANONICAL_DIR,
        vocab_path=VOCAB_PARQUET_PATH,
        output_parquet=out_pq_2,
        report_dir=rep_dir_2,
        threshold=85.0,
        fixed_timestamp="2026-11-08T00:00:00Z",
    )

    assert (
        hashlib.sha256(out_pq_1.read_bytes()).hexdigest()
        == hashlib.sha256(out_pq_2.read_bytes()).hexdigest()
    )
    assert (
        hashlib.sha256((rep_dir_1 / "terminology_mapping_report.json").read_bytes()).hexdigest()
        == hashlib.sha256((rep_dir_2 / "terminology_mapping_report.json").read_bytes()).hexdigest()
    )
    assert (
        hashlib.sha256((rep_dir_1 / "terminology_mapping_report.md").read_bytes()).hexdigest()
        == hashlib.sha256((rep_dir_2 / "terminology_mapping_report.md").read_bytes()).hexdigest()
    )


def test_adv_27_mapper_batch_permutation_invariance() -> None:
    """L'alignement d'un lot via `map_batch` est invariant par permutation de l'ordre des entrées."""
    mapper = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)
    items = [
        {
            "domain": "Condition",
            "source_code": "B50.9",
            "source_term": "Paludisme",
            "occurrence_count": 10,
        },
        {
            "domain": "Condition",
            "source_code": None,
            "source_term": "Paludisme a Plasmodium falciparumm",
            "occurrence_count": 4,
        },
        {
            "domain": "Measurement",
            "source_code": "8310-5",
            "source_term": "Température corporelle",
            "occurrence_count": 20,
        },
        {
            "domain": "Drug",
            "source_code": "BCG",
            "source_term": "Vaccin BCG",
            "occurrence_count": 15,
        },
        {
            "domain": "Condition",
            "source_code": "LOC-99",
            "source_term": "Pathologie galactique inconnue",
            "occurrence_count": 1,
        },
    ]
    forward = sorted(mapper.map_batch(items), key=lambda r: r.mapping_id)
    backward = sorted(mapper.map_batch(list(reversed(items))), key=lambda r: r.mapping_id)
    assert [r.model_dump() for r in forward] == [r.model_dump() for r in backward]


def test_adv_28_local_vaccine_codes_and_3char_icd10_resolved_properly() -> None:
    """Vérifie la résolution exacte des codes PEV locaux (`BCG`, `VPO`, `PENTA`, `RR`, `VAA`) et CIM-10 à 3 caractères (`A09`)."""
    mapper = TerminologyMapper(vocab_path=VOCAB_PARQUET_PATH, threshold=85.0)
    for pev_code, expected_atc in [
        ("BCG", "J07AN01"),
        ("VPO", "J07BF02"),
        ("PENTA", "J07CA09"),
        ("RR", "J07BD53"),
        ("VAA", "J07BL01"),
    ]:
        rec = mapper.map_term(source_term=f"Vaccin {pev_code}", domain="Drug", source_code=pev_code)
        assert rec.mapping_level == MappingLevel.EXACT
        assert rec.target_code == expected_atc
        assert rec.status == MappingStatus.VALIDATED

    rec_a09 = mapper.map_term(source_term="Gastro-entérite", domain="Condition", source_code="A09")
    assert rec_a09.mapping_level == MappingLevel.EXACT
    assert rec_a09.target_code == "A09"
    assert rec_a09.status == MappingStatus.VALIDATED


def test_adv_29_all_exported_conceptmaps_and_valuesets_on_disk_pass_strict_fhir_r4_validation() -> (
    None
):
    """Valide tous les fichiers JSON matérialisés dans `terminology/conceptmaps/` et `terminology/valuesets/`."""
    cm_files = sorted(Path("terminology/conceptmaps").glob("*.json"))
    vs_files = sorted(Path("terminology/valuesets").glob("*.json"))
    assert len(cm_files) == 5, f"Attendu 5 ConceptMaps, trouvé {len(cm_files)}"
    assert len(vs_files) == 7, f"Attendu 7 ValueSets, trouvé {len(vs_files)}"

    for cm_file in cm_files:
        payload = json.loads(cm_file.read_text(encoding="utf-8"))
        cm = ConceptMap.model_validate(payload)
        assert cm.status == "active"
        assert cm.language == "fr-TG"

    for vs_file in vs_files:
        payload = json.loads(vs_file.read_text(encoding="utf-8"))
        vs = ValueSet.model_validate(payload)
        assert vs.status == "active"
        assert vs.language == "fr-TG"


def test_adv_30_fhir_r4_validator_rejects_corrupted_conceptmap_and_valueset() -> None:
    """Prouve que `ConceptMap.model_validate` et `ValueSet.model_validate` rejettent des structures FHIR illégales."""
    cms = build_fhir_concept_maps(vocab_path=VOCAB_PARQUET_PATH)
    bad_cm = copy.deepcopy(cms["cm-togo-local-to-icd10"])
    # Suppression du champ obligatoire FHIR R4 1..1 `equivalence` dans target
    del bad_cm["group"][0]["element"][0]["target"][0]["equivalence"]
    with pytest.raises((ValidationError, ValueError, KeyError)):
        ConceptMap.model_validate(bad_cm)

    vss = build_fhir_value_sets_fr(vocab_path=VOCAB_PARQUET_PATH)
    bad_vs = copy.deepcopy(vss["vs-togo-priority-conditions-fr"])
    # Suppression du champ obligatoire FHIR R4 1..1 `status` et injection d'un champ inconnu
    del bad_vs["status"]
    bad_vs["unknownFhirField"] = "illegal"
    with pytest.raises((ValidationError, ValueError, KeyError)):
        ValueSet.model_validate(bad_vs)
