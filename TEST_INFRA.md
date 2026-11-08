# Test Infrastructure Specification — Étape 10: Terminologies et ConceptMaps

## 1. Test Philosophy

The test infrastructure for **Étape 10** (*Terminologies et ConceptMaps*) of the Togo Health Data Pipeline (`fhir-pipeline`) enforces the architectural and clinical governance rules defined in `AGENT.md` (§6, §7, §10, §13), `ORIGINAL_REQUEST.md`, `PROJECT.md`, `technique.md`, `ADR D-09`, and `VAL-002`:

1. **Opaque-Box & Requirement-Driven Verification**:
   Tests verify public contracts, Pydantic v2 schemas, DuckDB vocabulary queries, offline Athena caching, 3-level RapidFuzz clinical alignment, and HL7 FHIR R4 `ConceptMap` / French `ValueSet` exports without coupling to private implementation details.

2. **Strict Pydantic v2 Contract Enforcement (`strict=True, extra="forbid", frozen=True`)**:
   All terminology mapping models (`TerminologyMappingRecord`, `DomainMappingMetrics`, `TerminologyMappingReport`, `AthenaCacheResult`) enforce:
   - `strict=True`: No silent type coercion.
   - `extra="forbid"`: Immediate rejection of undeclared attributes.
   - `frozen=True`: Record immutability after instantiation.

3. **Clinical Alignment Safety Invariants (AGENT.md §6 & §10, VAL-002)**:
   - **3-Level Alignment Hierarchy**:
     - **Level 1 (`EXACT`, score = 100.0)**: Exact code match (`ICD10`, `SNOMED`, `LOINC`, `ATC`) or exact normalized French/English label/synonym -> `status = "validé"` (`MappingStatus.VALIDATED`).
     - **Level 2 (`APPROXIMATE`, `threshold <= score < 100.0`)**: RapidFuzz approximate match above threshold -> `target_code` populated, **`status = "à revoir"` (`MappingStatus.TO_REVIEW`) mandatory** (never auto-validated!).
     - **Level 3 (`MANUAL_REVIEW`, `score < threshold`)**: Score below threshold -> **strict prohibition of promoting a target code** (`target_code = None`, `target_system = None`, `omop_concept_id = 0`, `standard_concept_id = 0`, `status = "à revoir"`), while `candidate_code` may retain the best observed candidate for human review only.

4. **Offline-First & ADR D-09 Compliance**:
   All tests run 100% offline with zero external network requests, leveraging `terminology/sample_vocabularies.parquet` (< 1 MB), `data/canonical/*.parquet`, or synthetic Athena ZIP/CSV archives in `tmp_path`.

5. **Official HL7 FHIR R4 Validation (`fhir.resources`)**:
   Every generated `ConceptMap` and French `ValueSet` (`language = "fr-TG"`) is structurally validated against `fhir.resources.R4B.conceptmap.ConceptMap` and `fhir.resources.R4B.valueset.ValueSet` with deterministic UUID v5 identifiers.

6. **Progressive Testability & Strict Mode Gate (`STRICT_E2E=1`)**:
   - In standard mode (`uv run pytest`), unimplemented milestone components skip cleanly (`0 failed`).
   - In strict mode (`STRICT_E2E=1 uv run pytest`), all Étape 10 symbols, options, and invariants must be present and pass 100%.

---

## 2. Feature Inventory & Traceability Matrix (Étape 10)

| Feature ID | Feature Name | Description | Source Requirement | Primary Test File | Tiers Covered |
|---|---|---|---|---|---|
| **FEAT-TERM-01** | Terminology Enums & Schemas | `MappingLevel`, `MappingMethod`, `MappingStatus`, `TerminologyMappingRecord` | `AGENT.md §6, §10` | `tests/test_terminology_mapping.py` | Tier 1, Tier 2 |
| **FEAT-TERM-02** | Clinical Safety Veto on Schemas | Reject `APPROXIMATE` with `"validé"` and `MANUAL_REVIEW` with non-null `target_code` | `AGENT.md §6, VAL-002` | `tests/test_terminology_mapping.py` | Tier 2 |
| **FEAT-TERM-03** | DuckDB Vocabulary Store | `TerminologyDuckDBStore` exact code/term lookup & domain candidate queries | `PROJECT.md §Étape 10` | `tests/test_terminology_mapping.py` | Tier 1, Tier 2 |
| **FEAT-TERM-04** | Offline Athena Cache & ZIP Ingestion | `fetch_athena_vocabularies` & `validate_athena_cache` with SHA-256 manifest | `ADR D-09` | `tests/test_terminology_mapping.py` | Tier 1, Tier 2, Tier 3 |
| **FEAT-TERM-05** | Level 1 Exact Mapper | Exact code & normalized French synonym alignment across 9 priority pathologies | `VAL-002` | `tests/test_terminology_mapping.py` | Tier 1 |
| **FEAT-TERM-06** | Level 2 RapidFuzz Approximate Mapper | Fuzzy alignment (`score >= threshold`) strictly tagged `"à revoir"` | `AGENT.md §6, §10` | `tests/test_terminology_mapping.py` | Tier 1, Tier 2 |
| **FEAT-TERM-07** | Level 3 Manual Review Guard | Strict non-promotion below threshold (`target_code=None`, `omop_concept_id=0`) | `AGENT.md §6, §10` | `tests/test_terminology_mapping.py` | Tier 2, Tier 3 |
| **FEAT-TERM-08** | Canonical Terminology Pipeline | `run_terminology_mapping_pipeline` over `data/canonical/*.parquet` + reports | `ORIGINAL_REQUEST R3` | `tests/test_terminology_mapping.py` | Tier 3, Tier 4 |
| **FEAT-TERM-09** | FHIR R4 ConceptMap Exporter | 4+ `ConceptMap` resources validated by `fhir.resources` with UUID v5 | `ORIGINAL_REQUEST R3` | `tests/test_terminology_mapping.py` | Tier 1, Tier 3, Tier 4 |
| **FEAT-TERM-10** | FHIR R4 French ValueSet Exporter | 5+ `ValueSet` resources in French (`fr-TG`) validated by `fhir.resources` | `ORIGINAL_REQUEST R3` | `tests/test_terminology_mapping.py` | Tier 1, Tier 3, Tier 4 |
| **FEAT-TERM-11** | Typer CLI `terminology` Suite | `map`, `fetch-athena`, `export-conceptmaps`, `list-pathologies`, `validate-vocabularies`, `inspect-sample` | `ORIGINAL_REQUEST R4` | `tests/test_cli_terminology.py` | Tiers 1–4 |

---

## 3. Test Tier Architecture (106 Tests across Étape 10)

### Tier 1: Nominal Feature Coverage
- **T1.1 – T1.8 (`schemas.py`)**: Enum values (`EXACT`, `APPROXIMATE`, `MANUAL_REVIEW`, `"validé"`, `"à revoir"`), package re-exports in `src.terminology`, valid record instantiation across all 3 levels, `DomainMappingMetrics`, `TerminologyMappingReport`, `AthenaCacheResult`.
- **T1.9 – T1.14 (`athena.py`)**: DuckDB concept queries, domain/vocabulary filtering, exact code lookups (`B50.9`, `J18.9`, `8310-5`, `8480-6`, `P01BF01`, `J05AR13`), exact French term lookups, offline Athena cache materialization.
- **T1.15 – T1.18 (`mapper.py`)**: Level 1 exact code alignment across all 9 Togolese priority pathologies, exact French term alignment without source code, Level 2 RapidFuzz approximate alignment with mandatory `"à revoir"` status, deterministic UUID v5 `mapping_id`.
- **T1.19 – T1.20 (`fhir_exports.py`)**: Generation and `fhir.resources` R4 validation of 4+ `ConceptMap` resources and 5+ French `ValueSet` (`fr-TG`) resources.
- **CLI T1.1 – T1.12 (`test_cli_terminology.py`)**: Help texts, zero-argument executions (exit code 0) for `list-pathologies`, `validate-vocabularies`, `inspect-sample`, `map`, `fetch-athena`, and `export-conceptmaps`.

### Tier 2: Boundary Conditions & Clinical Governance Vetoes
- **T2.1 – T2.7 (`schemas.py`)**: `extra="forbid"`, `frozen=True` immutability, `strict=True` type checking, `similarity_score` bounds $[0.0, 100.0]$, rejection of `APPROXIMATE` with `"validé"`, rejection of `MANUAL_REVIEW` with non-None `target_code` or `"validé"`.
- **T2.8 – T2.11 (`athena.py`)**: Unknown code lookup returns `None`, missing Parquet raises `FileNotFoundError`, `dry_run=True` writes nothing, `validate_athena_cache` detects corrupted SHA-256 manifests.
- **T2.12 – T2.17 (`mapper.py` & `fhir_exports.py`)**: Strict non-promotion below threshold on unknown terms (`Syndrome mystérieux idiopathique X99`, etc.), whitespace-only terms, high-threshold (`99.5%`) demotion, invalid threshold bounds (`0.0`, `105.0`), `dry_run=True` no-op on disk.

### Tier 3: Cross-Feature & Combinatorial Interactions
- **T3.1**: Local synthetic Athena `.zip` archive (`CONCEPT.csv`) ingestion into Parquet cache and SHA-256 verification.
- **T3.2**: Mixed-level batch processing (`map_batch`) combining Exact, RapidFuzz Approximate, and Manual Review records.
- **T3.3**: End-to-end JSON export and reload validation of `ConceptMap` and `ValueSet` files.
- **T3.4**: Domain-filtered pipeline execution (`domain_filter="Condition"`).

### Tier 4: Real-World Lakehouse Scenarios & Idempotence
- **T4.1**: Bitwise UUID v5 idempotence of generated `ConceptMap` and `ValueSet` resources across repeated runs.
- **T4.2**: Full execution of `run_terminology_mapping_pipeline` over `data/canonical/*.parquet` (`conditions`, `observations`, `medications`, `immunizations`), verifying 100% Pydantic v2 compliance of `terminology_mappings.parquet` and Markdown/JSON audit reports.
- **T4.3**: Cryptographic SHA-256 idempotence of `terminology_mappings.parquet` across two consecutive runs.

---

## 4. Execution Commands

### Run Étape 10 Test Suite (Progressive Mode)
```bash
uv run pytest tests/test_terminology_mapping.py tests/test_cli_terminology.py -v
```

### Run Étape 10 Test Suite in Strict Mode (Gate M5)
```bash
STRICT_E2E=1 uv run pytest tests/test_terminology_mapping.py tests/test_cli_terminology.py -v
```

### Linter & Formatting Verification
```bash
uv run ruff check tests/test_terminology_mapping.py tests/test_cli_terminology.py
uv run ruff format --check tests/test_terminology_mapping.py tests/test_cli_terminology.py
```
