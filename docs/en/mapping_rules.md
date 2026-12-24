# End-to-End Cleaning, Record Linkage, and Mapping Rules Specification

> **Ethical Notice**: 100% of data processed by these rules is algorithmically synthetic (`seed = 42`). No real patient data (PHI/PII) is ever used.

This document specifies all declarative rules and transformation algorithms executed by `fhir-pipeline` across the Medallion Lakehouse layers: **Bronze -> Silver -> Splink MPI -> Canonical Model -> 3-Tier Terminology -> Togo HL7 FHIR R4 -> OMOP CDM 5.4 -> AI Parquet/CSV Exports**.

---

## 1. Core Engineering Invariants (`AGENT.md` §2)

1. **Immutability of `data/raw/` (`INV-01`)**: raw input files are strictly read-only and verified via SHA-256 checksums.
2. **End-to-end record lineage**: every row and every generated resource retains `source_file`, `source_row` (or `source_id`), `ingested_at`, and `content_hash`.
3. **Determinism and idempotence**: all FHIR and MPI identifiers use deterministic **UUID v5** derivation; no `uuid4`, unseeded randomness, or wall-clock drift enters business logic (`T(T(x)) == T(x)`).
4. **No silent clinical decisions**: any terminology or facility match below confidence thresholds is tagged `"à revoir"` (or `concept_id = 0` in OMOP) and never silently promoted to validated status.
5. **Explicit quarantine with zero silent data loss**: records violating structural or biological invariants are routed to `data/quarantine/` with a codified error reason (`accepted + quarantined == input`).

---

## 2. Silver Declarative Cleaning Rules (`config/cleaning_rules.yaml` - Step 7)

Every cell mutation executed by `CleaningEngine` is logged to `data/silver/cleaning_audit_log.parquet` (`table_name`, `source_row`, `column_name`, `original_value`, `cleaned_value`, `rule_applied`, `timestamp`). On the nominal 1,000-patient cohort, **3,363 cells** are deterministically repaired and audited.

| Rule ID | Category | Target Columns | Transformation Logic & Governance |
| :--- | :--- | :--- | :--- |
| `RULE-DATE-001` | Dates | `birth_date`, `start_date`, `end_date`, `onset_date`, `prescribed_date`, `occurrence_date` | Multi-format date parsing (`DD/MM/YYYY`, `DD-MM-YY`, `YYYY.MM.DD`, compact) into **ISO 8601 (`YYYY-MM-DD`)** with 2-digit pivot year (`<= 25 -> 20YY`, `> 25 -> 19YY`). |
| `RULE-DATE-002` | Dates (`VAL-003`) | `patients.birth_date` | Approximate French age expressions (*"environ 40 ans"*, *"~ 68 ans"*, *"né vers 2022"*) converted to **July 1st** of the inferred birth year (`YYYY-07-01`) with `age_precision = "approximate-year"`. |
| `RULE-NAME-001` | Identity | `family_name`, `given_name` | Unicode **NFC** normalization, whitespace collapsing, uppercase family names (`KOUDJO-ÉWÉ`), and title-cased given names (`Afi Séna`). |
| `RULE-NAME-002` | Identity | `family_name`, `given_name` | Detects and strips duplicated given-name prefixes concatenated into `family_name` (e.g., `Dzifa SANVEE` with given name `Dzifa` -> `SANVEE`). |
| `RULE-ENCO-001` | Encoding | `family_name`, `given_name`, `address_city`, `facility_name`, `reason_display`, `icd10_display` | Deterministic repair of UTF-8 strings misdecoded as Latin-1 / CP1252 Mojibake (`LomÃ©` -> `Lomé`, `HÃ´pital` -> `Hôpital`). |
| `RULE-MEAS-001` | Measurements | `value_string`, `value_numeric`, `value_quantity` | Francophone decimal comma conversion (`38,9` -> `38.9`) prior to numeric casting. |
| `RULE-MEAS-002` | UCUM Units (`VAL-007`) | `value_unit`, `value_numeric` | Strict UCUM normalization (`°C -> Cel`, `mmHg -> mm[Hg]`). **Blood pressure magnitude safety** (`LOINC 8480-6` / `8462-4`): values recorded in `cmHg` (e.g., `16 cmHg`) are rescaled by `x10` to `160.0 mm[Hg]`. Blood glucose conversion `g/L <-> mmol/L` (factor `5.551`). |
| `RULE-CLIN-001` | Clinical Labels | `reason_display`, `icd10_display`, `snomed_display` | Strips `(forme libre)` suffixes and expands common French clinical abbreviations (`palu -> Paludisme`, `HTA -> Hypertension artérielle`, `IRA -> Infection respiratoire aiguë`, `GEA -> Gastro-entérite aiguë`, `TB -> Tuberculose`). |
| `RULE-FACI-001` | Geography (`VAL-009`) | `facility_name` | Fuzzy matching (`rapidfuzz.fuzz.token_sort_ratio`, threshold `80.0%`) against `togo_health_geography.parquet` (185 facilities, 44 districts, 6 regions). Scores `< 80%` are flagged `"à revoir"`. |
| `RULE-SENT-001` | Sentinels | `phone_number`, `quantity`, `value_numeric`, `duration_days`, `address_city` | Converts hospital sentinel placeholders (`-1`, `999`, `-999`, `9999`, `NA`, `ND`, `N/A`, `INCONNU`, `?`, `NULL`, `MISSING`) into typed nulls (`None` / `pd.NA`). |

---

## 3. Probabilistic Master Patient Index - Splink MPI (`src/matching/` - Step 8)

The **Splink 5** Fellegi-Sunter engine running on **DuckDB** deduplicates `data/silver/patients.parquet` into `data/silver/patient_mpi_linkage.parquet` without mutating Silver tables (`INV-01`).

- **Blocking rules**: (1) exact normalized phone number, (2) `(family_name, address_region_code)` pair, (3) phonetic key + birth year window `+- 1 year`.
- **Three-tier decision thresholds (`VAL-004`)**:
  - `match_probability >= 0.95` (`AUTO_MERGE`): automatic cluster merge.
  - `0.70 <= match_probability < 0.95` (`HUMAN_REVIEW`): routed to manual stewardship without automatic merge.
  - `match_probability < 0.70` (`DISTINCT`): kept as separate patient identities.
- **Enforced invariants**:
  - `INV-02` (cross-sex biological veto): prohibits merging records with discordant biological sex (`male` vs `female`) regardless of lexical score.
  - `INV-03` (order-independent master ID): `mpi_id = TG-MPI-{UUIDv5(NAMESPACE, min(source_patient_ids))}`.

---

## 4. Strict Pydantic v2 Canonical Clinical Model (`src/canonical_model/` - Step 9)

All 9 canonical entities (`CanonicalPatient`, `CanonicalFacility`, `CanonicalEncounter`, `CanonicalCondition`, `CanonicalObservation`, `CanonicalMedication`, `CanonicalImmunization`, `CanonicalPregnancy`, `CanonicalAggregateIndicator`) enforce `strict=True`, `extra="forbid"`, and `frozen=True`.

- **Quarantine routing (`data/quarantine/canonical_quarantine.parquet`)**:
  - `VAL_ERR_CLINICAL_CONSISTENCY`: rejects any pregnancy or obstetric record linked to a `gender == "male"` patient (`INV-02`).
  - `VAL_ERR_PYDANTIC`: isolates observations lacking both numeric (`value_numeric`) and qualitative (`value_string`) payloads after sentinel cleanup (42 incomplete RDT rows isolated on the 1,000-patient cohort).
  - `VAL_ERR_INVALID_REFERENCE` / `VAL_ERR_GEOGRAPHY`: unresolved patient or facility foreign keys.
- **Deterministic EPI vaccine facility repair**: sentinel `facility_id` values on immunization records are deterministically recovered via their parent encounter (`encounter_id`).

---

## 5. Three-Tier Terminology Alignment (`src/terminology/` - Step 10)

Clinical terms are aligned to **ICD-10**, **SNOMED CT**, **LOINC**, **ATC**, and **OMOP Standard Concepts** (backed by local DuckDB Athena cache or `terminology/sample_vocabularies.parquet` < 1 MB per `ADR D-09`):

| Tier | Match Method | Threshold / Criterion | Governance Status | Downstream Behavior (FHIR / OMOP) |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1 (`EXACT`)** | `EXACT_CODE` / `EXACT_TERM` | Exact code or curated French/English synonym (`VAL-002`) | `"validé"` | Standard code emitted in FHIR and `standard_concept_id` in OMOP. |
| **Tier 2 (`APPROXIMATE`)** | `APPROXIMATE_RAPIDFUZZ` | Lexical similarity `>= 85.0%` | `"à revoir"` *(enforced by Pydantic validator)* | Candidate recorded for human review; never silently promoted to `"validé"`. |
| **Tier 3 (`MANUAL_REVIEW`)** | Below `< 85.0%` or unmapped | Insufficient similarity (`VAL-010`) | `"à revoir"` | `target_code = None`, `standard_concept_id = 0` in OMOP while preserving original `*_source_value`. |

Published artifacts: **5 FHIR R4 `ConceptMap`** files (`terminology/conceptmaps/*.json`) and **7 `fr-TG` `ValueSet`** files (`terminology/valuesets/*.json`).

---

## 6. Canonical to Togo HL7 FHIR R4 Mapping (`config/fhir_mapping_rules.yaml` - Steps 11 to 13)

Canonical namespace: `http://interop-sante.gouv.tg/fhir`. Every FHIR logical ID is derived via `deterministic_fhir_id(resource_type, business_key)` (UUID v5) and packaged into idempotent transactional Bundles (`HTTP PUT`) ordered topologically by dependency.

| Canonical Entity | FHIR R4 Resource | Togo National Profile (`ig/`) | Key Mapping Rules |
| :--- | :--- | :--- | :--- |
| Ministry / Regions / Districts | `Organization` | `togo-organization` | National Ministry of Health, 6 regional directorates, and 44 health districts. |
| `CanonicalFacility` | `Location` | `togo-location` | 185 health facilities (`CHU`, `CHR`, `HD`, `CMS`, `USP`), GPS coordinates, and `managingOrganization`. |
| `CanonicalPatient` | `Patient` | `togo-patient` | Master identifier `http://interop-sante.gouv.tg/fhir/sid/mpi`, `togo-ext-age-precision` extension (`EXACT`, `YEAR_ONLY`, `ESTIMATED`), residence region/district. |
| `CanonicalEncounter` | `Encounter` | `togo-encounter` | `AMB` (ambulatory), `IMP` (inpatient), `EMER` (emergency) classes, ISO period, `Patient` and `Location` references. |
| `CanonicalCondition` | `Condition` | `togo-condition` | Dual ICD-10 + SNOMED CT coding when aligned, `togo-ext-pathology-group` extension (`MALARIA`, `ARI`, `DIARRHEA`, `HIV`, `TB`, `HTA`, `DIABETES`, `SMI`, `MALNUTRITION`). |
| `CanonicalObservation` | `Observation` | `togo-observation` | LOINC + UCUM `valueQuantity` or qualitative HL7 `v2-0078` (`POS`/`NEG`) & SNOMED (`260373001`/`260415000` for TB GeneXpert). Automatic grouping of systolic (`8480-6`) + diastolic (`8462-4`) measurements into LOINC **`85354-9`** blood pressure panels per `(mpi_id, encounter_id)`. |
| Obstetric acts / `CanonicalPregnancy` | `Procedure` | `togo-procedure` | C-sections and maternal procedures coded in SNOMED CT / ICD-10 (`O80`, `O82`, `Z34`), guarded by `INV-02` (female subject required). |
| `CanonicalMedication` | `MedicationRequest` | `togo-medication-request` | WHO ATC coding (`medicationCodeableConcept`), `intent = "order"`, dosage and duration in days. |
| `CanonicalImmunization` | `Immunization` | `togo-immunization` | Togo EPI vaccines (`BCG`, `VPO`, `PENTA`, `RR`, `VAA`), `protocolApplied.doseNumberPositiveInt >= 1` (`inv-imm-dose` invariant). |
| `CanonicalAggregateIndicator` | `MeasureReport` | FHIR R4 `MeasureReport` (`summary`) | Monthly district-level aggregate series (`separate_measure_reports: true`), **strictly zero `Patient` references** (`INV-04`), re-exported to DHIS2 (`dataValueSets` JSON and ADX XML). |

All resources preserve their 4 lineage tags in `meta.tag` (`http://interop-sante.gouv.tg/fhir/cs/traceability`).

---

## 7. HL7 FHIR R4 to OMOP CDM 5.4 ETL (`config/omop_mapping_rules.yaml` - Steps 15 & 16)

The relational OMOP CDM 5.4 schema (`cdm54` + `vocab`) is exported to analytical Parquet (`data/gold/omop/`) and loadable into PostgreSQL 15 (`omop_cdm`).

| FHIR R4 Resource | OMOP CDM 5.4 Table | Transformation Rules & Standard Concepts |
| :--- | :--- | :--- |
| `Location` / `Organization` | `LOCATION` & `CARE_SITE` | `country_concept_id = 4075697` (Togo); `place_of_service_concept_id`: `8717` (`CHU`/`CHR`/Hospital) or `8756` (`CMS`/`USP`). |
| `Patient` | `PERSON` & `OBSERVATION_PERIOD` | `gender_concept_id`: `8507` (`male`), `8532` (`female`). `OBSERVATION_PERIOD` spans `[min, max]` across **all** clinical event tables for each person (`32817`), guaranteeing zero out-of-period events (`DQD-PLAU-004 = 0`). |
| `Encounter` | `VISIT_OCCURRENCE` | `visit_concept_id`: `9202` (`AMB`), `9201` (`IMP`), `9203` (`EMER`); `visit_type_concept_id = 32827`. |
| `Condition` | `CONDITION_OCCURRENCE` | Maps ICD-10 to Standard SNOMED CT via Athena `'Maps to'`; raw ICD-10 preserved in `condition_source_value`. |
| `Observation` (numeric / lab) | `MEASUREMENT` | Unpacks LOINC `85354-9` BP panels into atomic `8480-6` and `8462-4` rows; maps UCUM units (`Cel -> 586323`, `mm[Hg] -> 8876`, `g/L -> 8636`, `mmol/L -> 8753`, `kg -> 9529`, `cm -> 8582`); maps qualitative results (`POS -> 9191`, `NEG -> 9189`). |
| `Observation` (non-lab clinical) | `OBSERVATION` | Non-laboratory observations linked to `visit_occurrence_id` with `observation_type_concept_id = 32827`. |
| `MedicationRequest` | `DRUG_EXPOSURE` | Maps ATC to standard drug concept (`RxNorm` / standard `ATC`), quantity, and `days_supply`. |
| `Immunization` (Togo EPI) | `DRUG_EXPOSURE` | Maps EPI codes to ATC (`BCG -> J07AN01`, `VPO -> J07BF02`, `PENTA -> J07CA09`, `RR -> J07BD53`, `VAA -> J07BL01`) with `drug_type_concept_id = 32827` (*EHR encounter record*). |
| `Procedure` | `PROCEDURE_OCCURRENCE` | Maps SNOMED CT surgical/obstetric procedure (`procedure_type_concept_id = 32827`). |
| `MeasureReport` (DHIS2) | **EXCLUDED (`INV-04`)** | **Strict epidemiological isolation**: aggregate DHIS2 indicators never enter person-level OMOP tables; isolated in `data/gold/omop/gold_dhis2_indicators.parquet`. |

Any unmapped clinical label receives `*_concept_id = 0` while keeping `*_source_value`; domain-level `% concept 0` is audited by `pipeline omop dqd` (`<= 5.0%` threshold, **`0.00%`** measured on clinical domains in the nominal cohort).

---

## 8. AI Pseudonymization, Generalization, and Pandera Contracts (`config/ai_export_rules.yaml` - Step 17)

The analytical `data/gold/ai/parquet/*.parquet` (primary) and `data/gold/ai/csv/*.csv` (denormalized mirror) exports enforce `VAL-005`:

1. **Domain-separated salted HMAC-SHA256**: `HMAC-SHA256(PSEUDONYMIZATION_SALT, f"{domain}:{raw_id}")[:32]` (distinct domains for `person` and `visit`; development fallback salt is rejected when `ENVIRONMENT=production`).
2. **Quasi-identifier generalization**:
   - Birth year/date -> **6 age bands** (`0-4`, `5-14`, `15-24`, `25-49`, `50-64`, `65+`).
   - Exact clinical dates -> **calendar quarter** (`YYYY-Q1` to `YYYY-Q4`).
   - Geography -> **health region code only** (`TG-LOM`, `TG-MAR`, `TG-PLA`, `TG-CEN`, `TG-KAR`, `TG-SAV`) and **facility tier** (`CHU`, `CHR`, `CMS`, `USP`); all district codes, cities, GPS coordinates, and facility names are stripped.
3. **Anti-leakage enforcement & Feature/Target separation**:
   - Blocklist of **40 forbidden direct/quasi-identifier columns** and **6 forbidden regex value patterns** (`TG-MPI-*`, `TG-FAC-*`, district codes, exact ISO dates `YYYY-MM-DD`, Togolese phone numbers `+228`, email addresses).
   - Strict physical split between explanatory feature tables (`visit_features`, `patient_features`) and target tables (`visit_targets`, `patient_targets`), validated across **10 `strict=True` Pandera contracts**.
