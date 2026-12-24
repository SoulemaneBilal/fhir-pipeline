# Step-by-Step Reproduction Guide (Clean-Room External Execution)

> **100% Synthetic Data**: Every clinical cohort and DHIS2 aggregate series produced by this guide is algorithmically synthetic (`seed = 42`). No real patient data (PHI/PII) and no network access to real clinical systems is ever used.

This guide enables any external reviewer or engineer to clone the repository and reproduce the entire pipeline end-to-end, either via a **single self-contained offline command** or step-by-step alongside the containerized **OpenHIE / PostgreSQL OMOP CDM 5.4** stack.

---

## 1. System Prerequisites

- **Operating System**: Linux (Debian/Ubuntu/Fedora/RHEL), macOS, or WSL2
- **Python Package & Toolchain Manager**: [`uv`](https://docs.astral.sh/uv/) (`>= 0.4`), which automatically provisions an isolated **CPython 3.11** runtime
- **Optional (for live OpenHIE servers, containerized SUSHI, and PostgreSQL OMOP)**: **Docker Engine 24+** and **Docker Compose v2+**

Install `uv` if not already present:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## 2. Clone and One-Command Full Reproduction (Offline Mode)

From a clean terminal:

```bash
git clone https://github.com/SoulemaneBilal/fhir-pipeline.git
cd fhir-pipeline
uv python install 3.11
uv sync --frozen && uv run pipeline report before-after --from-clean
```

This single command:
1. Installs the locked Python 3.11 virtual environment (`uv.lock`);
2. Automatically bootstraps all **18 deterministic offline pipeline stages** (`N = 1,000` synthetic patients, `seed = 42`): ground truth, DHIS2 aggregates, multi-format controlled degradation, Raw/Bronze ingestion, 6D Bronze profiling, declarative Silver cleaning, Silver profiling, Splink MPI deduplication, Pydantic v2 canonical transformation, 3-tier terminology alignment, Togo FHIR R4 Bundle generation and validation, OMOP CDM 5.4 ETL, Kahn DQD audit, Pandera-validated AI Parquet/CSV exports, and AI Datasheet;
3. Publishes the consolidated comparison report to `docs/reports/before_after_report.md` and `docs/reports/before_after_report.json`.

**Fast 100-patient variant (~45 seconds, identical to GitHub Actions CI)**:
```bash
uv run pipeline report before-after --from-clean --patients 100 --seed 42
```

---

## 3. Stage-by-Stage Execution via the Unified CLI (`pipeline`)

Every Medallion Lakehouse layer can be executed independently and idempotently:

```bash
# 1. Togolese health geography (6 regions, 44 districts, 185 facilities) & vocabularies (< 1 MB)
uv run pipeline reference validate-geography
uv run pipeline terminology validate-vocabularies

# 2. Synthetic ground truth (1,000 patients + 5,280 monthly DHIS2 aggregate values)
uv run pipeline generation run --count 1000 --seed 42
uv run pipeline generation dhis2-demo --offline --seed 42

# 3. Controlled degradation (16 realistic corruption rules: CSV, Excel, broken FHIR, duplicates)
uv run pipeline degradation apply --rate 0.15 --seed 42

# 4. Raw ingestion (read-only SHA-256) and Bronze Parquet conversion
uv run pipeline raw ingest
uv run pipeline raw status --verify-hash
uv run pipeline bronze convert
uv run pipeline bronze validate
uv run pipeline bronze profile

# 5. Declarative Silver cleaning (10 rules) and Splink MPI record linkage
uv run pipeline silver clean
uv run pipeline silver validate
uv run pipeline silver report
uv run pipeline matching run
uv run pipeline matching audit

# 6. Pydantic v2 canonical model and 3-tier terminology alignment
uv run pipeline canonical transform
uv run pipeline canonical validate
uv run pipeline terminology fetch-athena --offline
uv run pipeline terminology map
uv run pipeline terminology export-conceptmaps

# 7. Togo FHIR Implementation Guide (containerized SUSHI when Docker is running)
uv run pipeline ig validate
uv run pipeline ig publish

# 8. Togo FHIR R4 transactional Bundle generation, validation, and DHIS2 export (JSON / ADX)
uv run pipeline fhir generate
uv run pipeline fhir validate
uv run pipeline fhir export-dhis2

# 9. OMOP CDM 5.4 ETL (local DuckDB / Parquet) and Kahn Data Quality Dashboard
uv run pipeline omop init --target duckdb
uv run pipeline omop transform --target duckdb
uv run pipeline omop dqd

# 10. AI-ready analytical exports (primary Parquet + mirror CSV + Pandera contracts)
uv run pipeline export-ai generate
uv run pipeline export-ai datasheet

# 11. Consolidated Before/After report and static secret scan
uv run pipeline report before-after
uv run pipeline security scan-secrets --strict
```

---

## 4. Full Containerized Stack Deployment (OpenHIE + PostgreSQL OMOP CDM 5.4 + SUSHI)

When Docker is available, launch the complete server infrastructure (PostgreSQL 15 dual database `hapi_fhir` / `omop_cdm`, HAPI FHIR JPA R4, MongoDB, and OpenHIM gateway):

```bash
# 1. Create a local .env file with freshly generated local secrets (git-ignored)
cp .env.example .env
sed -i "s/CHANGE_ME_DEV_ONLY_POSTGRES_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_MONGO_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_OPENHIM_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_HAPI_BEARER_TOKEN/$(openssl rand -hex 24)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_SALT_REPLACE_WITH_32_RANDOM_BYTES_MIN/$(openssl rand -hex 32)/g" .env

# 2. Compile FSH profiles using containerized SUSHI (ADR D-07)
uv run pipeline ig build --docker
uv run pipeline ig validate
uv run pipeline ig publish

# 3. Start containers (bound strictly to 127.0.0.1 for local security)
docker compose up -d
uv run pipeline infra status

# 4. Load validated FHIR R4 Bundles through the OpenHIM mediation gateway (ADR D-06)
uv run pipeline fhir load --use-openhim
uv run pipeline security verify-access-log

# 5. Initialize and populate the dedicated PostgreSQL omop_cdm database (ADR D-05)
uv run pipeline omop init --target postgres
uv run pipeline omop transform --target both
uv run pipeline omop dqd
```

Shut down local containers cleanly when finished:
```bash
docker compose down
```

---

## 5. Automated Quality, Property, and Coverage Verification

```bash
# Run Ruff linter and formatter checks (0 errors expected)
uv run ruff check . && uv run ruff format --check .

# Run the 100-synthetic-patient E2E test and algebraic property tests
STRICT_E2E=1 uv run pytest tests/test_e2e_100_patients.py tests/test_rules_and_properties.py --no-cov -v

# Run the full test suite (1,494 tests) with blocking coverage threshold (>= 80%)
STRICT_E2E=1 uv run pytest --cov=src --cov-report=term-missing
```
