# fhir-pipeline : Plateforme de Standardisation et d'Interopérabilité de Données de Santé (Togo)

[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/)
[![uv](https://img.shields.io/badge/packaged%20with-uv-purple.svg)](https://github.com/astral-sh/uv)
[![Standard HL7 FHIR R4](https://img.shields.io/badge/FHIR-R4%20(4.0.1)-firebrick.svg)](https://hl7.org/fhir/R4/)
[![OMOP CDM](https://img.shields.io/badge/OMOP%20CDM-5.4-darkblue.svg)](https://ohdsi.github.io/CommonDataModel/)
[![Architecture](https://img.shields.io/badge/Architecture-OpenHIE-forestgreen.svg)](https://openhie.org/)
[![Code License: Apache-2.0](https://img.shields.io/badge/Code%20License-Apache%202.0-blue.svg)](LICENSE)
[![Data License: CC BY 4.0](https://img.shields.io/badge/Data%20License-CC%20BY%204.0-orange.svg)](LICENSE-DATA)

**Langues / Languages** : **[Français (Section I)](#fr)** | **[English (Section II)](#en)**

---

<a id="fr"></a>
# I. Documentation en Français (Langue Principale)

## 1. Présentation et Contexte Sanitaire Togolais

**fhir-pipeline** est un pipeline de données médicales déterministe, idempotent et traçable de bout en bout, conçu pour résoudre la fragmentation des systèmes d'information de santé en Afrique de l'Ouest dans le contexte de la **République Togolaise** (**6 régions sanitaires**, **44 districts sanitaires**, **185 formations sanitaires** réparties sur 4 niveaux pyramidaux : `CHU`, `CHR`, `Hôpitaux de District`, `CMS` et `USP`).

Il ingère des sources hétérogènes et dégradées (exports agrégés **DHIS2**, classeurs **Excel** multi-onglets, fichiers **CSV** de logiciels cliniques propriétaires simulés, Bundles **FHIR** invalides) couvrant les priorités épidémiologiques nationales (paludisme, IRA, diarrhées, VIH/SIDA, tuberculose, HTA, diabète, santé maternelle et infantile, malnutrition et vaccination **PEV**) pour produire :
1. Des **Bundles transactionnels HL7 FHIR R4 (4.0.1)** conformes au **Guide d'Implémentation FHIR Togo** (9 profils nationaux compilés par SUSHI et publiés via GitHub Pages), chargés dans **HAPI FHIR JPA** via **OpenHIM** et ré-exportables en agrégats **DHIS2** (`dataValueSets` JSON et ADX XML) ;
2. Un entrepôt de recherche **OMOP CDM 5.4** (PostgreSQL 15 dédié `omop_cdm` et exports analytiques DuckDB/Parquet), audité selon les règles **OHDSI Achilles & Data Quality Dashboard (Kahn)** avec étanchéité stricte vis-à-vis des agrégats DHIS2 (`INV-04`) ;
3. Des tables analytiques pseudonymisées prêtes pour l'IA en **Apache Parquet (cible prioritaire)** et **CSV dénormalisé (miroir secondaire)**, validées par **10 contrats Pandera `strict=True`** avec séparation stricte entre variables explicatives (`*_features`) et cibles (`*_targets`) et accompagnées d'une **Fiche de Données (Datasheet)**.

---

## 2. Note sur le Caractère 100 % Synthétique des Données et Conformité Légale

> **Déclaration Éthique et Juridique Inviolable :**  
> **100 % des données utilisées, générées et testées dans ce dépôt sont algorithmiquement synthétiques (`seed = 42`) ou issues de référentiels publics agrégés.**  
> **Aucune donnée réelle à caractère personnel ni aucun dossier médical d'un patient réel (au Togo ou ailleurs) n'est inclus, traité ou dérivé dans ce projet.**

Les mesures techniques de sécurité (absence totale de secrets vérifiée par double scan CI Python + Gitleaks, authentification Bearer/Basic sur HAPI FHIR, journal d'accès structuré inspiré IHE ATNA chaîné en SHA-256, pseudonymisation HMAC-SHA256 salée par domaine et généralisation des quasi-identifiants) sont documentées au regard de la **Loi togolaise n° 2019-014** (rôle de l'**IPDCP**), de la **Convention de Malabo** et du **RGPD** dans [`docs/conformite_protection_donnees.md`](docs/conformite_protection_donnees.md) *(document technique devant être relu par un juriste et un DPO avant tout déploiement sur données réelles)*.

---

## 3. Schéma d'Architecture (Lakehouse Medallion, OpenHIE, OMOP 5.4 & IA)

```mermaid
flowchart TD
    subgraph Sources["Sources Multi-Formats (Synthétiques Dégradées)"]
        S1["DHIS2 dataValueSets JSON<br/>(5 280 agrégats mensuels)"]
        S2["Excel Multi-Onglets & CSV<br/>(Consultations, Labo, PEV)"]
        S3["Bundles FHIR Altérés<br/>(16 règles de corruption)"]
    end

    subgraph Medallion["Lakehouse Medallion (DuckDB + Parquet + Traçabilité SHA-256)"]
        RAW["Couche RAW (data/raw/)<br/>Lecture seule immuable (INV-01)"]
        BRONZE["Couche BRONZE (data/bronze/)<br/>Typage Parquet + 4 colonnes d'audit + Profilage 6D"]
        SILVER["Couche SILVER (data/silver/)<br/>10 règles déclaratives + Audit cellulaire (3 363 réparations)"]
        MPI["Master Patient Index (Splink 5)<br/>1 015 -> 1 000 patients (F1 = 100 %, veto trans-sexe INV-02)"]
        CANON["Modèle Canonique Pydantic v2 (strict=True)<br/>9 entités pivots + Quarantaine explicite (42 isolés)"]
        TERM["Service Terminologique 3 Niveaux<br/>CIM-10, SNOMED CT, LOINC, ATC + 5 ConceptMaps & 7 ValueSets"]
    end

    subgraph Gold["Couches GOLD & Interopérabilité"]
        FHIR["Gold HL7 FHIR R4 Togo (data/gold/fhir/)<br/>9 profils IG SUSHI + UUID v5 + 7 830 ressources 100 % valides"]
        OPENHIE["Architecture OpenHIE Conteneurisée<br/>Passerelle OpenHIM -> HAPI FHIR JPA (Bearer Auth + Audit ATNA)"]
        DHIS2_OUT["Export Agrégé DHIS2<br/>dataValueSets JSON & ADX XML (0 fuite patient)"]
        OMOP["Gold OMOP CDM 5.4 (PostgreSQL omop_cdm & Parquet)<br/>0 % concept_id=0 clinique + Achilles & DQD Kahn (100 % ajusté)"]
        AI["Gold IA (Parquet prioritaire + CSV miroir)<br/>HMAC-SHA256 + 10 contrats Pandera + Datasheet"]
    end

    S1 & S2 & S3 --> RAW --> BRONZE --> SILVER --> MPI --> CANON
    TERM --> CANON
    CANON --> FHIR
    FHIR --> OPENHIE
    FHIR --> DHIS2_OUT
    FHIR --> OMOP --> AI
```

---

## 4. Résultats Chiffrés Certifiés (`N = 1 000` patients synthétiques, `seed = 42`)

Toutes les métriques ci-dessous sont calculées automatiquement et vérifiables via `uv run pipeline report before-after` ([`docs/reports/before_after_report.md`](docs/reports/before_after_report.md)) et `uv run pytest --cov=src` ([`docs/reports/test_coverage_report.md`](docs/reports/test_coverage_report.md)) :

| Dimension Évaluée | Avant (Bronze Dégradé) | Après (Silver / Gold) | Résultat / Garantie |
| :--- | :---: | :---: | :--- |
| **Score global qualité 6D (ISO 25012)** | **99,21 %** | **99,45 %** (+0,24 pt) | Exactitude, Cohérence, Unicité, Validité et Actualité à **100,00 %** en Silver |
| **Détection & réparation cellulaire** | 1 051 altérations injectées | **3 363** cellules normalisées | Rappel de détection **99,90 %** (`1 050 / 1 051`), 100 % tracé dans `cleaning_audit_log.parquet` |
| **Déduplication MPI Splink 5** | 1 015 dossiers patients | **1 000** patients maîtres | `TP = 15, FP = 0, FN = 0` (**Précision = 100,00 %**, **Rappel = 100,00 %**, **F1 = 100,00 %**), 0 fusion trans-sexe |
| **Récupération vs Vérité Terrain** | 7 011 événements cliniques | **6 969** acceptés + **42** en quarantaine | **99,40 %** récupérés (**100,00 % réconciliés**, 0 perte silencieuse) ; **5 280 / 5 280 (100 %)** agrégats DHIS2 |
| **Alignement terminologique 3 niveaux** | Libellés libres francophones | **50 / 55** termes alignés (**90,91 %**) | 45 Niveau 1 (`validé`), 5 Niveau 2 (`à revoir`), 5 Niveau 3 (`à revoir`, 0 promotion abusive) |
| **Conformité HL7 FHIR R4 Togo** | Bundles FHIR corrompus | **7 830** ressources validées | **100,00 %** valides sur les 9 profils nationaux Togo (`0` erreur en couche finale) |
| **Qualité OMOP CDM 5.4 (DQD Kahn)** | - | **1 000** `PERSON`, **6 969** faits cliniques | **0,00 %** `concept_id = 0` clinique, **0** orphelin FK, **100,00 %** DQD ajusté (`31/37 PASS`, `6` justifiés, `0` bloquant) |
| **Exports IA Parquet/CSV & Confidentialité** | Identifiants directs présents | **10 / 10** tables Pandera `strict=True` | **0 fuite** d'identifiant direct sur 98 colonnes, séparation `features` / `targets`, idempotence SHA-256 |
| **Suite de tests & Couverture CI** | - | **1 494** tests (`1 493` réussis, `0` échec) | **89,69 %** lignes couvertes (**85,55 %** combiné `branch=true`, seuil bloquant `>= 80 %`), **0** alerte secret |

---

## 5. Guide de Démarrage en Une Commande (Quickstart Reproductible)

### Prérequis
- **Linux, macOS ou WSL2**
- Gestionnaire [`uv`](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`), qui installe automatiquement **CPython 3.11** isolé
- *(Optionnel)* **Docker Engine 24+ & Docker Compose v2+** pour l'exécution des serveurs HAPI FHIR, OpenHIM, PostgreSQL `omop_cdm` et du compilateur SUSHI

### Option A : Exécution Complète de Bout en Bout en Une Seule Commande (100 % Hors Ligne)
```bash
git clone https://github.com/SoulemaneBilal/fhir-pipeline.git
cd fhir-pipeline
uv python install 3.11 && uv sync --frozen && uv run pipeline report before-after --from-clean
```
Cette commande unique exécute successivement les **18 étapes déterministes** depuis un dépôt vierge (`N = 1 000` patients, `seed = 42`), alimente toutes les couches `data/` (`truth`, `degraded`, `raw`, `bronze`, `silver`, `canonical`, `gold/fhir`, `gold/omop`, `gold/ai`, `quarantine`) et génère tous les rapports dans `docs/reports/`.

Pour une vérification rapide sur **100 patients synthétiques** (~45 secondes, identique au job E2E de GitHub Actions) :
```bash
uv run pipeline report before-after --from-clean --patients 100 --seed 42
```

### Option B : Déploiement avec la Pile Conteneurisée OpenHIE & PostgreSQL OMOP CDM 5.4
```bash
# 1. Préparer un fichier .env local avec des secrets générés aléatoirement (ignoré par Git)
cp .env.example .env
sed -i "s/CHANGE_ME_DEV_ONLY_POSTGRES_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_MONGO_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_OPENHIM_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_HAPI_BEARER_TOKEN/$(openssl rand -hex 24)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_SALT_REPLACE_WITH_32_RANDOM_BYTES_MIN/$(openssl rand -hex 32)/g" .env

# 2. Compiler et valider le Guide d'Implémentation FHIR Togo via SUSHI Docker (ADR D-07)
uv run pipeline ig build --docker && uv run pipeline ig validate && uv run pipeline ig publish

# 3. Démarrer PostgreSQL 15 (hapi_fhir + omop_cdm), HAPI FHIR JPA et OpenHIM (liés sur 127.0.0.1)
docker compose up -d && uv run pipeline infra status

# 4. Charger les Bundles FHIR validés via OpenHIM (ADR D-06) et alimenter PostgreSQL OMOP (ADR D-05)
uv run pipeline fhir load --use-openhim
uv run pipeline omop init --target postgres
uv run pipeline omop transform --target both
uv run pipeline omop dqd
uv run pipeline export-ai generate
```

### Principales Commandes de la CLI (`uv run pipeline --help`)

| Étape / Domaine | Commande CLI Exacte | Description |
| :--- | :--- | :--- |
| Référentiels Togo | `uv run pipeline reference validate-geography` | Vérifie les 6 régions, 44 districts et 185 FOSA |
| Vérité terrain & DHIS2 | `uv run pipeline generation run --count 1000 --seed 42` | Génère la cohorte étalon et `pipeline generation dhis2-demo --offline --seed 42` |
| Dégradation contrôlée | `uv run pipeline degradation apply --rate 0.15 --seed 42` | Applique les 16 règles de corruption multi-formats |
| Raw & Bronze | `uv run pipeline raw ingest && uv run pipeline bronze convert` | Ingestion SHA-256 immuable et conversion Parquet typée |
| Nettoyage Silver | `uv run pipeline silver clean && uv run pipeline silver report` | Exécute les 10 règles déclaratives et le rapport 6D |
| MPI Splink 5 | `uv run pipeline matching run && uv run pipeline matching audit` | Déduplication probabiliste et F1-score contre vérité terrain |
| Modèle canonique | `uv run pipeline canonical transform && uv run pipeline canonical validate` | Validation Pydantic v2 stricte des 9 entités pivots |
| Terminologie 3 niveaux | `uv run pipeline terminology map && uv run pipeline terminology export-conceptmaps` | Alignement CIM-10/SNOMED/LOINC/ATC, 5 ConceptMaps & 7 ValueSets |
| IG FHIR Togo | `uv run pipeline ig build --docker && uv run pipeline ig publish` | Compilation SUSHI, validation des 9 profils et site statique |
| FHIR R4 & DHIS2 | `uv run pipeline fhir generate && uv run pipeline fhir validate && uv run pipeline fhir export-dhis2` | Bundles transactionnels UUID v5, quarantaine et export DHIS2 JSON/ADX |
| ETL & Qualité OMOP | `uv run pipeline omop init && uv run pipeline omop transform && uv run pipeline omop dqd` | Chargement OMOP CDM 5.4, exclusion DHIS2 (`INV-04`) et audit DQD Kahn |
| Exports IA & Datasheet | `uv run pipeline export-ai generate && uv run pipeline export-ai datasheet` | Parquet prioritaires, CSV miroirs, contrats Pandera et Datasheet |
| Rapport & Sécurité | `uv run pipeline report before-after && uv run pipeline security scan-secrets --strict` | Rapport comparatif consolidé et analyse statique de secrets |

---

## 6. Documentation, Guide d'Implémentation FHIR (GitHub Pages) et Gouvernance

- **Documentation technique bilingue** :
  - Règles de nettoyage, rapprochement et mapping : [`docs/fr/regles_mapping.md`](docs/fr/regles_mapping.md) | [`docs/en/mapping_rules.md`](docs/en/mapping_rules.md)
  - Guide détaillé de reproduction : [`docs/fr/guide_reproduction.md`](docs/fr/guide_reproduction.md) | [`docs/en/reproduction_guide.md`](docs/en/reproduction_guide.md)
  - Architecture URI & OpenHIE : [`docs/architecture_uri.md`](docs/architecture_uri.md) | [`docs/architecture_openhie.md`](docs/architecture_openhie.md)
  - Conformité Loi togolaise n° 2019-014 & RGPD : [`docs/conformite_protection_donnees.md`](docs/conformite_protection_donnees.md)
  - Rapports générés automatiquement : [`docs/reports/before_after_report.md`](docs/reports/before_after_report.md), [`docs/reports/ai_datasheet.md`](docs/reports/ai_datasheet.md), [`docs/reports/omop_dqd/dqd_report.md`](docs/reports/omop_dqd/dqd_report.md), [`docs/reports/test_coverage_report.md`](docs/reports/test_coverage_report.md)
- **Publication du Guide d'Implémentation FHIR Togo (GitHub Pages)** : le workflow [`.github/workflows/publish-ig.yml`](.github/workflows/publish-ig.yml) compile automatiquement les sources FSH (`ig/`), valide les 9 profils nationaux et déploie le site HTML accompagné des 37 définitions JSON téléchargeables sur GitHub Pages (`https://soulemanebilal.github.io/fhir-pipeline/`).
- **Registres de gouvernance** : [`docs/journal/DECISIONS.md`](docs/journal/DECISIONS.md) (`ADR D-01` à `D-09`), [`docs/journal/A_VALIDER.md`](docs/journal/A_VALIDER.md) (`VAL-001` à `VAL-011`) et [`docs/journal/JOURNAL.md`](docs/journal/JOURNAL.md).

---

## 7. Licences Distinctes (Code vs Données Synthétiques)

- **Code source logiciel (`src/`, `tests/`, `docker/`, `.github/`)** : distribué sous licence **[Apache License 2.0](LICENSE)** (aligné sur `pyproject.toml`).
- **Données synthétiques générées, échantillons terminologiques synthétiques (< 1 Mo), catalogues YAML (`config/`) et documentations (`docs/`)** : distribués sous licence **[Creative Commons Attribution 4.0 International (CC BY 4.0)](LICENSE-DATA)**.
- **Spécifications du Guide d'Implémentation FHIR Togo (`ig/`)** : dédiées au domaine public sous **CC0-1.0** (`ig/sushi-config.yaml`). Les vocabulaires externes tiers (Athena complet, SNOMED CT) ne sont pas redistribués dans ce dépôt (`ADR D-09`).

---
---

<a id="en"></a>
# II. English Documentation (Full Mirror)

## 1. Overview and Togolese Healthcare Context

**fhir-pipeline** is a deterministic, idempotent, end-to-end traceable health data engineering pipeline built to address health information fragmentation in West Africa, tailored to the **Republic of Togo** (**6 health regions**, **44 health districts**, **185 health facilities** across 4 care tiers: `CHU`, `CHR`, `District Hospitals`, `CMS`, and `USP`).

It ingests fragmented, degraded multi-format sources (**DHIS2** aggregate payloads, multi-sheet **Excel** workbooks, simulated proprietary clinical **CSV** extracts, and broken **FHIR** Bundles) spanning Togo's priority disease burden (malaria, acute respiratory infections, diarrheal diseases, HIV/AIDS, tuberculosis, hypertension, diabetes, maternal and child health, malnutrition, and **EPI** immunizations) and transforms them into:
1. **Validated HL7 FHIR R4 (4.0.1) transactional Bundles** conforming to the **Togo National FHIR Implementation Guide** (9 national profiles compiled with containerized SUSHI and published via GitHub Pages), mediated through **OpenHIM** into **HAPI FHIR JPA**, with **DHIS2** aggregate re-export (`dataValueSets` JSON and ADX XML);
2. A relational **OMOP CDM 5.4** research warehouse (dedicated PostgreSQL 15 `omop_cdm` database and DuckDB/Parquet analytical tables) audited against **OHDSI Achilles & Data Quality Dashboard (Kahn)** checks, enforcing strict isolation of DHIS2 aggregates (`INV-04`);
3. Domain-salted pseudonymized AI-ready datasets in **Apache Parquet (primary target)** and **denormalized CSV (secondary mirror)**, verified by **10 `strict=True` Pandera schema contracts** with physical feature/target separation (`*_features` vs `*_targets`) and an accompanying **AI Datasheet**.

---

## 2. 100% Synthetic Data Notice and Regulatory Compliance

> **Mandatory Ethical and Legal Notice:**  
> **100% of data used, generated, and tested in this repository is algorithmically synthetic (`seed = 42`) or derived from public aggregate metadata.**  
> **No real personal health information (PHI/PII) and no real patient record (from Togo or anywhere else) is ever stored, processed, or derived in this project.**

Technical safeguards (zero-secret policy enforced in CI via dual Python scanner + Gitleaks, Bearer/Basic access control on HAPI FHIR, SHA-256 hash-chained IHE ATNA-inspired NDJSON access logs, domain-separated salted HMAC-SHA256 pseudonymization, and quasi-identifier generalization) are documented against **Togolese Data Protection Law No. 2019-014** (**IPDCP**), the **AU Malabo Convention**, and the **EU GDPR** in [`docs/conformite_protection_donnees.md`](docs/conformite_protection_donnees.md) *(engineering compliance note requiring legal counsel and DPO review prior to any real-data deployment)*.

---

## 3. Audited Quantitative Results (`N = 1,000` synthetic patients, `seed = 42`)

All metrics below are computed reproducibly by code via `uv run pipeline report before-after` ([`docs/reports/before_after_report.md`](docs/reports/before_after_report.md)) and `uv run pytest --cov=src` ([`docs/reports/test_coverage_report.md`](docs/reports/test_coverage_report.md)):

| Evaluated Dimension | Before (Degraded Bronze) | After (Silver / Gold) | Verified Outcome |
| :--- | :---: | :---: | :--- |
| **6D Data Quality Score (ISO 25012)** | **99.21%** | **99.45%** (+0.24 pt) | Accuracy, Consistency, Uniqueness, Validity, and Timeliness at **100.00%** in Silver |
| **Cell-Level Corruption Detection & Repair** | 1,051 injected alterations | **3,363** normalized cells | **99.90%** detection recall (`1,050 / 1,051`), 100% logged in `cleaning_audit_log.parquet` |
| **Splink 5 Probabilistic MPI Linkage** | 1,015 source patient rows | **1,000** master patients | `TP = 15, FP = 0, FN = 0` (**Precision = 100.00%**, **Recall = 100.00%**, **F1 = 100.00%**), 0 cross-sex merges |
| **Ground-Truth Recovery Rate** | 7,011 clinical records | **6,969** accepted + **42** quarantined | **99.40%** clinical recovery (**100.00% reconciled**, 0 silent loss); **5,280 / 5,280 (100%)** DHIS2 aggregates |
| **3-Tier Terminology Alignment** | Unstandardized French labels | **50 / 55** terms mapped (**90.91%**) | 45 Tier 1 (`validé`), 5 Tier 2 (`à revoir`), 5 Tier 3 (`à revoir`, 0 silent clinical guesses) |
| **Togo HL7 FHIR R4 Conformance** | Corrupted input FHIR Bundles | **7,830** validated resources | **100.00%** valid against all 9 Togo national profiles (`0` errors in final Gold layer) |
| **OMOP CDM 5.4 Quality (Kahn DQD)** | - | **1,000** `PERSON`, **6,969** clinical facts | **0.00%** clinical `concept_id = 0`, **0** FK orphans, **100.00%** adjusted DQD (`31/37 PASS`, `6` justified, `0` blocking) |
| **AI Parquet/CSV Exports & Privacy** | Direct identifiers present | **10 / 10** `strict=True` Pandera tables | **0 direct identifier leaks** across 98 columns, strict `features` / `targets` split, SHA-256 idempotent |
| **Automated Test Suite & CI Coverage** | - | **1,494** tests (`1,493` passed, `0` failed) | **89.69%** line coverage (**85.55%** combined `branch=true`, CI floor `>= 80%`), **0** secret alerts |

---

## 4. One-Command Quickstart (External Clean-Room Reproduction)

### Prerequisites
- **Linux, macOS, or WSL2**
- [`uv`](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`), which automatically provisions an isolated **CPython 3.11** interpreter
- *(Optional)* **Docker Engine 24+ & Docker Compose v2+** for live HAPI FHIR, OpenHIM, PostgreSQL `omop_cdm`, and containerized SUSHI builds

### Option A: One-Command End-to-End Offline Execution
```bash
git clone https://github.com/SoulemaneBilal/fhir-pipeline.git
cd fhir-pipeline
uv python install 3.11 && uv sync --frozen && uv run pipeline report before-after --from-clean
```
This single command executes all **18 deterministic offline stages** from an empty workspace (`N = 1,000` patients, `seed = 42`), populates every `data/` layer, and regenerates all reports in `docs/reports/`.

For a fast **100-synthetic-patient** end-to-end run (~45 seconds, identical to GitHub Actions CI):
```bash
uv run pipeline report before-after --from-clean --patients 100 --seed 42
```

### Option B: Full Containerized OpenHIE & PostgreSQL OMOP CDM 5.4 Stack
```bash
cp .env.example .env
sed -i "s/CHANGE_ME_DEV_ONLY_POSTGRES_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_MONGO_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_OPENHIM_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_HAPI_BEARER_TOKEN/$(openssl rand -hex 24)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_SALT_REPLACE_WITH_32_RANDOM_BYTES_MIN/$(openssl rand -hex 32)/g" .env

uv run pipeline ig build --docker && uv run pipeline ig validate && uv run pipeline ig publish
docker compose up -d && uv run pipeline infra status
uv run pipeline fhir load --use-openhim
uv run pipeline omop init --target postgres
uv run pipeline omop transform --target both
uv run pipeline omop dqd
uv run pipeline export-ai generate
```

---

## 5. Documentation Index, GitHub Pages IG, and Dual Licensing

- **Bilingual Engineering & Mapping Documentation**:
  - End-to-End Mapping Rules: [`docs/en/mapping_rules.md`](docs/en/mapping_rules.md) | [`docs/fr/regles_mapping.md`](docs/fr/regles_mapping.md)
  - Step-by-Step Reproduction Guide: [`docs/en/reproduction_guide.md`](docs/en/reproduction_guide.md) | [`docs/fr/guide_reproduction.md`](docs/fr/guide_reproduction.md)
  - Togo FHIR Implementation Guide (GitHub Pages workflow): [`.github/workflows/publish-ig.yml`](.github/workflows/publish-ig.yml) (`https://soulemanebilal.github.io/fhir-pipeline/`)
- **Separate Code and Data Licenses**:
  - **Software Source Code (`src/`, `tests/`, `docker/`, `.github/`)**: **[Apache License 2.0](LICENSE)**.
  - **Synthetic Datasets, Declarative Rule Catalogs (`config/`), and Documentation (`docs/`)**: **[Creative Commons Attribution 4.0 International (CC BY 4.0)](LICENSE-DATA)**.
  - **Togo FHIR Implementation Guide Artifacts (`ig/`)**: **CC0-1.0** (`ig/sushi-config.yaml`). External third-party vocabularies (full OHDSI Athena, SNOMED CT) are never redistributed in this repository (`ADR D-09`).
