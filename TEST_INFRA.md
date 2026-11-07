# Test Infrastructure Specification — Étape 8: Master Patient Index & Splink Record Linkage

## 1. Test Philosophy

The test infrastructure for Étape 8 of the Togo Health Data Pipeline (`fhir-pipeline`) adheres to the core engineering principles articulated in `AGENT.md`, `SYNTHESE_PROJET.md`, and architectural decisions `docs/journal/DECISIONS.md`:

1. **Opaque-Box Specification Verification**:
   Tests verify behavioral contracts, schema definitions, clinical rules, and domain invariants as specified in authoritative requirements (`ORIGINAL_REQUEST.md`, `PROJECT.md`, ADR D-08, ADR D-09, VAL-004), without coupling to ephemeral implementation details.

2. **Inviolable Clinical Invariant: Zero Sex Fusion (INV-02)**:
   In the Togolese clinical and epidemiological context, biological sex (`gender`: `'male'` vs `'female'`) is an absolute barrier. Any model proposing or allowing linkage between individuals of incompatible biological sexes violates clinical integrity. The test suite rigorously asserts that synthetic and real pairs with incompatible sexes are **never** linked or clustered, regardless of name, birth date, or address similarities.

3. **Non-Destructive Linkage Architecture (INV-01)**:
   Source records in `data/silver/patients.parquet` are strictly immutable (read-only). Linkage is established solely via a dedicated 11-column cross-reference table (`data/silver/patient_mpi_linkage.parquet`) without modifying or deleting any source patient record.

4. **Strict Mathematical Determinism (Bit-for-Bit Idempotence & UUID v5)**:
   Master Patient Identifiers are derived deterministically using UUID v5 seeded by the canonical minimum patient ID within each cluster (`canonical_seed = min(sorted_pids)`). Identical cluster compositions must always produce identical `TG-MPI-{uuid_v5}` identifiers regardless of record ingestion order.

5. **Offline-First & Zero Network Dependencies**:
   Conforming to `AGENT.md` (§ 2.4, l. 121-125), all tests execute in complete network isolation. Outbound network requests to external servers are strictly forbidden.

6. **Host Environment Protection**:
   Tests must never alter, restart, or terminate pre-existing Docker containers running on the host system (`backend`, `backend-db`, `fhir`, `icd-api`, `frontend`).

7. **Progressive Testability & Strict Mode Gate**:
   Tests provide a `STRICT_E2E=1` gate mode where missing modules trigger test failures, while normal mode allows graceful skips during incremental development across milestones M1 to M5.

---

## 2. Feature Inventory & Traceability Matrix (Étape 8)

| Feature ID | Requirement | Domain / Target | Authoritative Source | Test Suite File | Test Tiers |
|---|---|---|---|---|---|
| **FEAT-MPI-01** | R1 | Splink 5 Settings & DuckDB Engine Setup | `technique.md:88`, `PROJECT.md` M1 | `tests/test_matching.py` | Tier 1, Tier 2 |
| **FEAT-MPI-02** | R1 | Togo Demographic Blocking Rules & Comparators | `technique.md:90`, `SYNTHESE_PROJET` D-08 | `tests/test_matching.py` | Tier 1, Tier 2 |
| **FEAT-MPI-03** | R1, INV-02 | Inviolable Zero Fusion Between Biological Sexes | `technique.md:91`, `AGENT.md` INV-02 | `tests/test_matching.py` | Tier 1, Tier 2, Tier 3 |
| **FEAT-MPI-04** | R2, VAL-004 | Three-Tier Decision Classification ($P \ge 0.95$, $0.70 \le P < 0.95$, $P < 0.70$) | `technique.md:90`, `VAL-004` | `tests/test_matching.py` | Tier 1, Tier 2 |
| **FEAT-MPI-05** | R2, INV-03 | Deterministic UUID v5 Master Patient Identifier | `technique.md:90`, `PROJECT.md` M2 | `tests/test_matching.py` | Tier 1, Tier 2, Tier 3 |
| **FEAT-MPI-06** | R2, INV-01 | 11-Column Cross-Reference Linkage Table Schema & Parquet Persistence | `PROJECT.md` M2, `spec_miner` | `tests/test_matching.py` | Tier 1, Tier 2 |
| **FEAT-MPI-07** | R2 | Manual Review Queue Logging (`docs/journal/A_VALIDER.md`) | `technique.md:90`, `A_VALIDER.md` | `tests/test_matching.py` | Tier 1, Tier 2 |
| **FEAT-MPI-08** | R4 | Ground-Truth Evaluation Engine (Precision, Recall $\ge 90\%$, F1, Confusion Matrix) | `technique.md:91`, `PROJECT.md` M3 | `tests/test_matching.py` | Tier 1, Tier 4 |
| **FEAT-MPI-09** | R3 | Typer CLI `pipeline matching run` & Options Execution | `ORIGINAL_REQUEST` R3, `PROJECT.md` M4 | `tests/test_cli_matching.py` | CLI Tests |
| **FEAT-MPI-10** | R3 | Typer CLI `pipeline matching audit` & Error Handling | `ORIGINAL_REQUEST` R3, `PROJECT.md` M4 | `tests/test_cli_matching.py` | CLI Tests |

---

## 3. Test Tier Architecture (Étape 8)

The test suite is structured into four distinct testing tiers ensuring thorough specification verification from isolated primitives to real-world datasets:

### Tier 1: Feature Coverage (Basic Functionality, $\ge 5$ test cases per feature)
- **T1.1 Splink 5 Settings & Engine**:
  - `test_settings_initialization_duckdb_backend`: verifies `SettingsCreator` builds valid Splink 5 settings with DuckDB API.
  - `test_settings_unique_id_column`: verifies `unique_id_column_name == "patient_id"`.
  - `test_settings_link_type_dedupe_only`: asserts `link_type == "dedupe_only"`.
  - `test_settings_demographic_comparisons_present`: asserts comparisons exist on `gender`, `family_name`, `given_name`, `birth_date`, `address_region_code`.
  - `test_run_linkage_returns_predictions_and_clusters`: verifies `run_linkage` outputs a pair of DataFrames.
- **T1.2 Demographic Blocking Rules & Comparisons**:
  - `test_blocking_rules_include_gender`: asserts all blocking rules include `gender`.
  - `test_blocking_rule_gender_given_birth`: verifies block on `(gender, given_name, birth_date)`.
  - `test_blocking_rule_gender_birth_region`: verifies block on `(gender, birth_date, address_region_code)`.
  - `test_name_comparison_levenshtein_thresholds`: asserts string comparison allows typos with Levenshtein distance 1 or 2.
  - `test_exact_match_comparisons_on_categorical_fields`: verifies exact match on `gender`, `address_region_code`.
- **T1.3 Inviolable Zero Sex Fusion Enforcement**:
  - `test_enforce_zero_sex_fusion_filters_cross_sex_pairs`: filters out pairs with `gender_l != gender_r`.
  - `test_enforce_zero_sex_fusion_preserves_same_sex_pairs`: preserves legitimate pairs with identical gender.
  - `test_zero_sex_fusion_opposite_genders_identical_names`: asserts pairs with identical names/birth dates but opposite sexes are rejected.
  - `test_zero_sex_fusion_empty_df_resilience`: asserts zero-sex enforcement handles empty prediction DataFrames without error.
  - `test_zero_sex_fusion_missing_gender_handling`: handles missing/null gender safely without false positive links.
- **T1.4 Three-Tier Decision Classification**:
  - `test_classify_pairs_auto_merge_tier`: pairs with $P \ge 0.95$ classified as `auto_merge`.
  - `test_classify_pairs_review_tier`: pairs with $0.70 \le P < 0.95$ classified as `manual_review`.
  - `test_classify_pairs_distinct_tier`: pairs with $P < 0.70$ classified as `distinct`.
  - `test_classify_pairs_partition_completeness`: sum of counts across three tiers equals total input pairs.
  - `test_classify_pairs_custom_thresholds`: verifies classification adapts correctly to custom thresholds (e.g., 0.90 / 0.60).
- **T1.5 Deterministic UUID v5 MPI Generation**:
  - `test_mpi_id_format_prefix`: verifies identifier starts with `TG-MPI-` followed by valid UUID v5 hex.
  - `test_mpi_id_deterministic_for_same_cluster`: same patient cluster yields identical MPI ID across multiple runs.
  - `test_mpi_id_order_invariance`: permutations of patient IDs within a cluster produce identical MPI ID (`min(sorted_pids)`).
  - `test_mpi_id_singleton_deterministic`: clusters of size 1 receive stable deterministic UUID v5.
  - `test_mpi_id_distinct_clusters_have_distinct_ids`: two distinct clusters receive different MPI IDs.
- **T1.6 11-Column Linkage Table**:
  - `test_linkage_table_schema_11_columns`: asserts exact 11 columns: `mpi_id`, `source_patient_id`, `cluster_id`, `cluster_size`, `link_tier`, `match_probability`, `match_weight`, `source_file`, `source_row`, `content_hash`, `linked_at`.
  - `test_linkage_table_row_count_equals_input_patients`: exactly 1 row per input patient record.
  - `test_linkage_table_no_null_primary_keys`: `mpi_id` and `source_patient_id` have 0 null values.
  - `test_linkage_table_preserves_audit_lineage`: `source_file`, `source_row`, and `content_hash` match source records.
  - `test_linkage_table_parquet_roundtrip`: table successfully writes to Parquet and re-reads identically.
- **T1.7 Manual Review Queue Logging**:
  - `test_record_manual_review_cases_creates_entry`: writes review pairs to `A_VALIDER.md`.
  - `test_record_manual_review_cases_idempotent`: repeated runs do not duplicate entries.
  - `test_record_manual_review_cases_empty_list`: 0 review cases gracefully leaves file intact.
  - `test_record_manual_review_cases_contains_demographic_context`: review entry includes names, birth dates, regions, and probability.
  - `test_record_manual_review_cases_return_count`: returns integer count of logged cases.
- **T1.8 Ground-Truth Evaluation Engine**:
  - `test_evaluation_metrics_dataclass_fields`: validates all fields on `EvaluationMetrics` (`tp`, `fp`, `fn`, `tn`, `precision`, `recall`, `f1_score`, etc.).
  - `test_evaluation_perfect_ground_truth_reconciliation`: evaluates synthetic 100% match yielding precision=1.0, recall=1.0.
  - `test_evaluation_zero_matches_yields_zero_recall`: evaluates empty predictions yielding recall=0.0.
  - `test_evaluation_confusion_matrix_sum`: asserts $TP + FP + FN + TN$ consistency.
  - `test_evaluation_f1_score_calculation`: verifies $F_1 = 2 \cdot \frac{P \cdot R}{P + R}$.

---

### Tier 2: Boundary & Corner Cases ($\ge 5$ test cases per feature)
- **T2.1 Edge Dates and Temporal Boundaries**:
  - Leap year birth dates (`2000-02-29`, `2004-02-29`).
  - Historical birth date boundaries (`1900-01-01`).
  - Contemporary birth dates (`2024-12-31`).
  - Estimated birth dates on July 1st (`1985-07-01`) with `is_estimated_birth_date=True`.
  - Exact birth date vs approximate-year birth date pairing.
- **T2.2 Null & Incomplete Demographics**:
  - Missing/null phone numbers (`phone_number = None`).
  - Null marital status or ethnic group.
  - Incomplete addresses (null district or city with known region).
  - Extreme telephone formatting differences (`+228 90 12 34 56` vs `90123456`).
  - Single-letter names or very short surnames.
- **T2.3 Demographic Collisions & Near-Homonyms**:
  - Identical names, identical birth dates, identical region, but opposite sexes (`male` vs `female`).
  - Identical names with different birth dates (different years).
  - Identical birth dates with completely different names (twins / cohort coincidence).
  - Name casing differences (`KOFFI` vs `Koffi` vs `koffi`).
  - Unicode NFC/NFD accent variations (`Gnassingbé` vs `Gnassingbe`).
  - Extra whitespace in surnames (`" Mensah "` vs `"Mensah"`).
- **T2.4 Extreme Cluster Sizes & Graphs**:
  - Singletons ($N = 1$): isolated patients receiving single-member cluster and deterministic MPI ID.
  - Duplicates ($N = 2$): standard 2-patient pairwise match.
  - Triads ($N = 3$): 3-patient transitive cluster where A matches B and B matches C.
  - Star graph clusters ($N = 5$): central hub linked to 4 peripheral variants.
  - Disconnected clusters with identical demographic keys across different sexes.
- **T2.5 Probability Threshold Boundaries**:
  - Exact match threshold: $P = 0.950000$ (must be `auto_merge`).
  - Just below match threshold: $P = 0.949999$ (must be `manual_review`).
  - Exact review threshold: $P = 0.700000$ (must be `manual_review`).
  - Just below review threshold: $P = 0.699999$ (must be `distinct`).
  - Extreme probabilities: $P = 1.000000$ and $P = 0.000000$.

---

### Tier 3: Cross-Feature Interactions
- **T3.1 Gender Conflict vs Extreme Name/Date Similarity**:
  - Two patients with identical family name, given name, birth date, phone, and region, but opposite sexes: assert absolute rejection (no link, distinct clusters).
- **T3.2 Region Conflict vs Phone Match**:
  - Two patients with identical phone number and name, but different administrative regions (e.g. migration from Kara to Grand Lomé): assert evaluation based on composite weights without hard failure.
- **T3.3 Shared Phone Number vs Different Patients**:
  - Family phone shared between siblings or spouses: distinct given names and birth dates prevent false positive merge.
- **T3.4 Inverted Names across Regions**:
  - Given name and family name swapped (`Lawson Sena` vs `Sena Lawson`) in different districts.
- **T3.5 Lexicographical Invariance under Cluster ID Shuffling**:
  - Randomizing patient record presentation order inside clusters yields identical canonical seed and identical `TG-MPI-{uuid_v5}`.
- **T3.6 Complex Transitive Cluster with Inconsistent Metadata**:
  - In a triad {A, B, C}, A links to B with high confidence, B links to C with review confidence: verifies cluster resolution and consistent lineage.

---

### Tier 4: Real-World Scenarios & Ground Truth Confrontation
- **T4.1 Real Silver Patient Cohort Execution**:
  - Executes linkage over all 1 015 patients in `data/silver/patients.parquet`.
  - Asserts exactly 1 015 rows in `patient_mpi_linkage.parquet`.
  - Asserts 0 null `mpi_id`s.
  - Asserts exactly 0 cross-gender merges in the produced clusters.
- **T4.2 Ground Truth Recall against `alterations_log.parquet`**:
  - Evaluates linkage against all 15 injected duplicates (`RULE-DUPL-001`).
  - Asserts Recall $\ge 90.0\%$ (target: **100.0%** = 15 / 15 detected).
  - Asserts Precision $\ge 85.0\%$.
  - Asserts $F_1 \ge 0.90$.
- **T4.3 Source Immutability (INV-01)**:
  - SHA-256 checksum of `data/silver/patients.parquet` is strictly invariant before and after linkage execution.
- **T4.4 Bit-for-Bit Idempotence**:
  - Two successive executions of the full matching pipeline produce bit-for-bit identical `patient_mpi_linkage.parquet` files.
- **T4.5 Host Docker Containers Sanctuarization**:
  - Pre-existing containers (`backend`, `backend-db`, `fhir`, `icd-api`, `frontend`) remain running, healthy, and untouched.

---

## 4. Typer CLI Test Specification (`tests/test_cli_matching.py`)

The CLI test suite tests the user-facing interface using Typer's `CliRunner`:

1. **`pipeline matching run` Standard Execution**:
   - Executes with default arguments.
   - Verifies exit code 0.
   - Verifies console output contains Rich summary table, volume metrics, and zero-sex-fusion banner.
   - Verifies output parquet file is created at target path.
2. **`pipeline matching run` Options & Flags**:
   - `--threshold-match`: custom float (e.g. `0.90`).
   - `--threshold-review`: custom float (e.g. `0.60`).
   - `--silver-path` / `-s`: custom input parquet path.
   - `--output-path` / `-o`: custom output parquet path.
   - `--dry-run`: runs matching without writing output parquet file to disk.
   - `--alterations-log` / `-a`: enables direct evaluation display with confusion matrix.
3. **`pipeline matching audit` Execution**:
   - Executes with default path (`docs/journal/A_VALIDER.md`).
   - Verifies exit code 0.
   - Verifies review cases table is displayed in console.
   - Custom `--file` / `-f` option pointing to specific review markdown file.
4. **CLI Validation & Error Handling**:
   - Non-existent input path triggers non-zero exit code and clear error message.
   - Threshold match $< 0.0$ or $> 1.0$ triggers error.
   - Threshold review $< 0.0$ or $> 1.0$ triggers error.
   - Inverted thresholds (`threshold_review > threshold_match`) triggers validation error.

---

## 5. Directory Layout & Artifacts

```
fhir-pipeline/
├── data/
│   ├── silver/
│   │   ├── patients.parquet                   # Immutable 1 015 silver patients
│   │   └── patient_mpi_linkage.parquet        # Generated 11-column cross-reference linkage table
│   └── degraded/
│       └── alterations_log.parquet            # Ground Truth duplicates (15 pairs RULE-DUPL-001)
├── docs/journal/
│   ├── A_VALIDER.md                           # Human review queue for ambiguous pairs
│   └── JOURNAL.md                             # Append-only engineering log
├── src/
│   ├── cli.py                                 # Typer CLI (matching run, matching audit)
│   └── matching/
│       ├── __init__.py                        # Public package exports
│       ├── config.py                          # Thresholds, UUID namespace, paths
│       ├── settings.py                        # Splink 5 SettingsCreator, blocking rules
│       ├── engine.py                          # Splink DuckDB linker execution
│       ├── classifier.py                      # Three-tier classification & zero sex fusion
│       ├── mpi.py                             # Deterministic UUID v5 derivation
│       ├── storage.py                         # 11-column linkage table & A_VALIDER logging
│       └── evaluation.py                      # Confusion matrix, precision, recall, F1
├── tests/
│   ├── test_matching.py                       # Unit and integration test suite (Tiers 1-4)
│   └── test_cli_matching.py                   # Typer CLI test suite
├── TEST_INFRA.md                              # This specification
└── TEST_READY.md                              # Test suite readiness & execution report
```

---

## 6. Test Runner Commands

```bash
# 1. Run Étape 8 matching test suite
uv run pytest tests/test_matching.py tests/test_cli_matching.py -v

# 2. Run with strict E2E mode (fails if any implementation module is missing)
STRICT_E2E=1 uv run pytest tests/test_matching.py tests/test_cli_matching.py -v

# 3. Run full non-regression test suite
uv run pytest

# 4. Check code style and formatting
uv run ruff check tests/test_matching.py tests/test_cli_matching.py
uv run ruff format --check tests/test_matching.py tests/test_cli_matching.py
```
