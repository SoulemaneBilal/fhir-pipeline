# Test Infrastructure Specification — Étape 9: Pivot vers le Modèle Canonique

## 1. Test Philosophy

The test infrastructure for Étape 9 of the Togo Health Data Pipeline (`fhir-pipeline`) adheres to the core engineering principles articulated in `AGENT.md`, `ORIGINAL_REQUEST.md`, `PROJECT.md`, `technique.md`, and `SYNTHESE_PROJET.md`:

1. **Opaque-Box & Requirement-Driven Verification**:
   Tests verify behavioral contracts, schema definitions, clinical rules, and domain invariants as specified in authoritative requirements (`ORIGINAL_REQUEST.md`, `PROJECT.md`, `technique.md`), without coupling to internal private methods. Validation is exercised through public Pydantic models, transformer mappers, quarantine managers, pipeline runners, and Typer CLI commands.

2. **Strict Pydantic v2 Contract Enforcement**:
   All 9 canonical domain entities (`Patient`, `Structure`/`Facility`, `Consultation`/`Encounter`, `Diagnostic`/`Condition`, `Examen`/`Observation`, `Médicament`/`Medication`, `Vaccination`/`Immunization`, `Grossesse`/`Pregnancy`, `IndicateurAgrege`/`AggregateIndicator`) and the base model (`CanonicalBaseModel`) must strictly enforce:
   - `strict=True`: Disallow implicit type coercions.
   - `extra="forbid"`: Reject undeclared attributes.
   - `frozen=True`: Guarantee object immutability.
   - `validate_assignment=True`: Ensure assignments are re-validated.

3. **Inviolable End-to-End Traceability (INV-01 & Base Model)**:
   Every canonical entity record inherits full lineage attributes: `source_file`, `source_row`, `source_id`, `content_hash` (SHA-256), `ingested_at`, `pipeline_version`, and `processed_at`. 100% of persisted canonical records maintain cryptographic link to their source origins.

4. **Inviolable Biological & Clinical Invariants (INV-02)**:
   - Biological Sex Invariant: Zero male pregnancy. Associating an individual with `gender != 'female'` to a pregnancy entity or obstetrical record triggers clinical inconsistency rejection (`VAL_ERR_CLINICAL_CONSISTENCY`) and routing to quarantine.
   - Posology Invariants: Medication quantities and treatment durations must be strictly positive (`quantity > 0`, `duration_days > 0`).
   - EPI Vaccine Invariants: Vaccination doses must be strictly bounded in $[1, 5]$ with valid Togolese Expanded Program on Immunization (PEV) antigens.

5. **Non-Blocking Quarantine Isolation (INV-06)**:
   Invalid or unparseable records never halt pipeline batch execution. Instead, rejected records are routed to `data/quarantine/canonical_quarantine.parquet` (and JSONL mirror) with codified reason codes (`VAL_ERR_*`), source identifiers, raw payload, and full error details, allowing 100% of compliant records to pivot smoothly to the canonical lakehouse.

6. **Absolute Segregation Between Individual Patients and Aggregate DHIS2 Data**:
   DHIS2 aggregate indicators (`CanonicalAggregateIndicator`) must remain completely segregated from individual patient records. No synthetic or real `Patient` or clinical encounter entity may ever be generated from aggregated statistics.

7. **Offline-First & Host Environment Protection**:
   All tests execute strictly offline with zero external network calls. Pre-existing Docker containers on the host (`backend`, `backend-db`, `fhir`, `icd-api`, `frontend`) are never touched, restarted, or altered.

8. **Progressive Testability & Strict Mode Gate**:
   Tests support incremental verification across Milestones M1 to M5:
   - In standard mode (`uv run pytest`), unwritten milestone components skip gracefully without failing the suite.
   - In strict mode (`STRICT_E2E=1 uv run pytest`), all components must be present and pass 100%.

---

## 2. Feature Inventory & Traceability Matrix (Étape 9)

| Feature ID | Feature Name | Description | Source Requirement | Primary Test File | Tiers Covered |
|---|---|---|---|---|---|
| **FEAT-CAN-01** | Non-Regression Baseline | 569/569 existing tests pass without regressions | `ORIGINAL_REQUEST R1` | Baseline Pytest | Baseline |
| **FEAT-CAN-02** | CanonicalBaseModel & Lineage | Base model with 7 mandatory traceability fields | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-03** | Strict Pydantic Configuration | `strict=True`, `extra="forbid"`, `frozen=True` | `PROJECT.md §M1` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-04** | CanonicalPatient | Strict Patient entity with IUP `TG-MPI-...`, demographics | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-05** | CanonicalFacility | Strict Facility (FOSA) entity with 4 pyramid levels | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-06** | CanonicalEncounter | Strict Encounter / Consultation entity | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-07** | CanonicalCondition | Strict Diagnosis entity with ICD-10 & 9 pathology groups | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-08** | CanonicalObservation | Strict Observation with LOINC & strict UCUM units | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-09** | CanonicalMedication | Strict Medication with ATC codes & positive doses | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-10** | CanonicalImmunization | Strict Immunization with PEV vaccines & doses 1-5 | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-11** | CanonicalPregnancy | Strict Pregnancy with gestational age & INV-02 veto | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-12** | CanonicalAggregateIndicator | Strict DHIS2 dataValueSets aggregate entity | `ORIGINAL_REQUEST R2` | `tests/test_canonical_models.py` | Tier 1, Tier 2 |
| **FEAT-CAN-13** | Bilingual Entity Aliases | French model aliases (`Patient`, `Structure`, etc.) | `PROJECT.md §M1` | `tests/test_canonical_models.py` | Tier 1 |
| **FEAT-CAN-14** | Quarantine Record Schema | Standardized `QuarantineRecord` & `VAL_ERR_*` codes | `ORIGINAL_REQUEST R3` | `tests/test_canonical_quarantine.py` | Tier 1, Tier 2 |
| **FEAT-CAN-15** | Non-blocking Quarantine Engine | Quarantine storage & non-blocking execution | `ORIGINAL_REQUEST R3` | `tests/test_canonical_quarantine.py` | Tier 1, Tier 2 |
| **FEAT-CAN-16** | Patient + MPI Transformer | Maps `patients.parquet` + `patient_mpi_linkage.parquet` | `ORIGINAL_REQUEST R3` | `tests/test_canonical_transformers.py` | Tier 1, Tier 3 |
| **FEAT-CAN-17** | Facility Transformer | Maps `togo_health_geography.parquet` | `ORIGINAL_REQUEST R3` | `tests/test_canonical_transformers.py` | Tier 1, Tier 3 |
| **FEAT-CAN-18** | Clinical Transformers | Maps encounters, conditions, observations, prescriptions | `ORIGINAL_REQUEST R3` | `tests/test_canonical_transformers.py` | Tier 1, Tier 3 |
| **FEAT-CAN-19** | Immunization Sentinel Repair | Deterministic repair of 28 facility sentinels via encounter | `ORIGINAL_REQUEST R3` | `tests/test_canonical_transformers.py` | Tier 1, Tier 3 |
| **FEAT-CAN-20** | Multi-table SMI Pregnancy | Correlates SMI conditions, LOINC 11884-4, folate | `ORIGINAL_REQUEST R3` | `tests/test_canonical_transformers.py` | Tier 1, Tier 3 |
| **FEAT-CAN-21** | DHIS2 Aggregate Transformer | Maps `dhis2_data_values.parquet` | `ORIGINAL_REQUEST R3` | `tests/test_canonical_transformers.py` | Tier 1, Tier 3 |
| **FEAT-CAN-22** | Canonical Pipeline Runner | Orchestrates lakehouse persistence `data/canonical/` | `ORIGINAL_REQUEST R3` | `tests/test_canonical_pipeline.py` | Tier 3, Tier 4 |
| **FEAT-CAN-23** | 100% Pydantic Lakehouse | 100% of accepted records pass Pydantic v2 validation | `ORIGINAL_REQUEST R3` | `tests/test_canonical_pipeline.py` | Tier 4 |
| **FEAT-CAN-24** | CLI `canonical transform` | Typer subcommand for Silver-to-Canonical transformation | `ORIGINAL_REQUEST R4` | `tests/test_cli_canonical.py` | CLI Tests |
| **FEAT-CAN-25** | CLI `canonical validate` | Typer subcommand for strict lakehouse validation | `ORIGINAL_REQUEST R4` | `tests/test_cli_canonical.py` | CLI Tests |

---

## 3. Test Tier Architecture

### Tier 1: Feature Coverage ($\ge 5$ test cases per feature)
Covers the happy paths and nominal specifications for each entity, transformer, quarantine manager, and CLI subcommand:
- **T1.1 Base Traceability**: Valid instantiation, lineage preservation, SHA-256 hash length (64 chars), ISO 8601 timestamps, default pipeline version.
- **T1.2 CanonicalPatient**: Valid demographics, IUP/MPI `TG-MPI-{UUIDv5}` formatting, estimated age flags, address regions (`TG-SAV` to `TG-LOM`), phone numbers.
- **T1.3 CanonicalFacility**: Valid FOSA codes (`TG-FAC-XXX`), hierarchy levels 1-4, category types, district/region mapping, active status.
- **T1.4 CanonicalEncounter**: Valid encounter classes (`ambulatory`, `inpatient`, `emergency`), start/end datetimes, facility linkage, patient linkage, status.
- **T1.5 CanonicalCondition**: Valid ICD-10 codes, 9 priority pathology groups, clinical/verification status, onset dates.
- **T1.6 CanonicalObservation**: Valid LOINC codes, numeric values with UCUM units (`Cel`, `mm[Hg]`, `g/L`, `mmol/L`, `wk`), string values (qualitative tests).
- **T1.7 CanonicalMedication**: Valid ATC codes, medication names, positive doses, duration in days, prescribed dates.
- **T1.8 CanonicalImmunization**: Valid PEV antigen codes (`BCG`, `PENTA`, `ROTA`, etc.), doses 1-5, lot numbers, occurrence dates.
- **T1.9 CanonicalPregnancy**: Valid female pregnancy, gestational age (1-45 weeks), delivery flags, ICD-10 obstetrical codes.
- **T1.10 CanonicalAggregateIndicator**: Valid DHIS2 element IDs, periods `YYYYMM`, positive counts, territorial segregation.
- **T1.11 Bilingual Aliases**: Verification of French aliases exporting the exact same Pydantic classes as English models.
- **T1.12 Quarantine Manager**: Adding failures, retrieving records, error codes categorization, Parquet serialization.
- **T1.13 Transformers**: Single-row nominal mapping for each of the 7 transformers.
- **T1.14 CLI Subcommands**: Nominal executions of `pipeline canonical transform` and `pipeline canonical validate`.

### Tier 2: Boundary & Corner Cases ($\ge 5$ test cases per feature)
Covers edge cases, extreme values, format violations, and deliberate schema corruptions:
- **T2.1 Extra Fields Rejection (`extra="forbid"`)**: Rejecting undeclared attributes across models.
- **T2.2 Type Coercion Rejection (`strict=True`)**: Rejection of string integers, integer booleans, float strings.
- **T2.3 Immutability Violation (`frozen=True`)**: Modifying attributes on instantiated entities raises `ValidationError` or `TypeError`.
- **T2.4 Inviolable Biological Sex Veto (INV-02)**: Instantiating `CanonicalPregnancy` or running pregnancy transformer with `gender == "male"` rejected into quarantine.
- **T2.5 Numeric Bounds & Posology Constraints**:
  - `CanonicalMedication`: `quantity <= 0` or `duration_days <= 0` rejected.
  - `CanonicalImmunization`: `dose_number < 1` or `dose_number > 5` rejected.
  - `CanonicalPregnancy`: `gestational_age_weeks < 1.0` or `> 45.0` rejected.
  - `CanonicalAggregateIndicator`: `value < 0` rejected.
  - `CanonicalFacility`: `pyramid_level < 1` or `> 4` rejected.
- **T2.6 Missing Required Fields & Nulls vs None**: Distinguishing between optional `None` fields and forbidden `null` on mandatory fields.
- **T2.7 Malformed Dates & Sentinel Values**: Invalid date strings, corrupted timestamps, sentinels (`999`, `-1`, `NA`).
- **T2.8 Floating Point NaN Handling**: Safe handling of pandas/numpy `NaN` values converted to `None` for optional floats.

### Tier 3: Cross-Feature Combinations & Pairwise Interactions
Covers multi-entity correlations and complex pipeline routing:
- **T3.1 Patient + MPI + Encounter + Condition + Pregnancy Joint Pipeline**:
  End-to-end tracing from patient demographic record to MPI linkage, through clinical consultation, diagnosis of pregnancy, and gestational observation.
- **T3.2 Mixed-Batch Quarantine Routing**:
  Processing a batch with 50% valid records and 50% corrupted records; asserting that all valid records reach the canonical lakehouse and 100% of invalid records are cataloged in quarantine without aborting the batch.
- **T3.3 Immunization Sentinel Repair Interaction**:
  Verifying that 28 immunizations with invalid `facility_id` sentinels correctly inherit their true `facility_id` from parent encounters in `encounters.parquet`.
- **T3.4 Multi-Table Pregnancy Derivation**:
  Correlating SMI condition records (`Z34.0`, `O80`), gestational age observation (`LOINC 11884-4`), and iron/folate prescription (`B03AA07`) to produce unified `CanonicalPregnancy` entities.

### Tier 4: Real-World Scenarios
Executes transformations on actual repository Parquet tables and verifies end-to-end lakehouse outputs:
- **T4.1 Full Silver-to-Canonical Lakehouse Transformation**:
  Transforms `data/silver/patients.parquet` (1,015 rows), `patient_mpi_linkage.parquet` (1,015 rows), `encounters.parquet` (1,302 rows), `conditions.parquet` (1,302 rows), `observations.parquet` (1,800 rows), `prescriptions.parquet` (1,302 rows), `immunizations.parquet` (305 rows), `data/reference/togo_health_geography.parquet` (185 rows), and `data/truth/dhis2/dhis2_data_values.parquet` (5,280 rows).
- **T4.2 100% Validation Verification**:
  Asserts that 100% of accepted records in `data/canonical/*.parquet` strictly conform to Pydantic v2 schemas.
- **T4.3 Quarantine File Inspection**:
  Asserts that `data/quarantine/canonical_quarantine.parquet` exists, is readable as Parquet, and conforms to the standardized quarantine schema.
- **T4.4 Idempotence Verification**:
  Asserts that executing the canonical transformation twice produces identical Parquet outputs bit-for-bit (invariance of content hash and record counts).

---

## 4. Test Suite File Structure

```
tests/
├── test_canonical_models.py       # Tiers 1 & 2: Pydantic v2 Schemas & Edge Cases (9 entities + base)
├── test_canonical_quarantine.py   # Tiers 1 & 2: Quarantine Engine & Error Taxonomies
├── test_canonical_transformers.py # Tiers 1 & 3: Silver-to-Canonical Transformers & Joins
├── test_canonical_pipeline.py     # Tiers 3 & 4: Pipeline Runner, Lakehouse & Real-World Scenarios
└── test_cli_canonical.py          # Typer CLI Integration Tests (transform, validate)
```

---

## 5. Execution Commands

### Run Step 9 Test Suite (Progressive Mode)
```bash
uv run pytest tests/test_canonical_models.py tests/test_canonical_quarantine.py tests/test_canonical_transformers.py tests/test_canonical_pipeline.py tests/test_cli_canonical.py -v
```

### Run Step 9 Test Suite in Strict Mode (Fails on Missing Modules)
```bash
STRICT_E2E=1 uv run pytest tests/test_canonical_models.py tests/test_canonical_quarantine.py tests/test_canonical_transformers.py tests/test_canonical_pipeline.py tests/test_cli_canonical.py -v
```

### Run Full Regression Suite (Steps 0 to 9)
```bash
uv run pytest
```

### Quality & Linter Checks
```bash
uv run ruff check tests/test_canonical_*.py tests/test_cli_canonical.py
uv run ruff format --check tests/test_canonical_*.py tests/test_cli_canonical.py
```
