# Architecture d'Interopérabilité OpenHIE : Pipeline FHIR Togo (Étape 14)

## 1. Vue d'ensemble (Français)

Cette architecture concrétise les 4 composants fondamentaux d'**OpenHIE** (Open Health Information Exchange) pour le système de santé du Togo autour d'une couche d'interopérabilité médiée par **OpenHIM** devant **HAPI FHIR JPA R4 (4.0.1)**, complétée par des échanges d'indicateurs agrégés **DHIS2** conformes aux standards **IHE ADX** (`urn:ihe:qrph:adx:2015`) et `dataValueSets` JSON.

### Schéma d'architecture OpenHIE

```mermaid
flowchart TB
    subgraph SOURCES["Sources hétérogènes (Togo, 100 % synthétiques/publiques)"]
        S1["Excel FOSA / CSV propriétaires / Bundles FHIR dégradés"]
        S2["DHIS2 Agrégats mensuels (44 districts x 12 mois)"]
    end

    subgraph PIPELINE["Pipeline Batch Typer (Étapes 5 à 13)"]
        P1["Bronze -> Silver -> MPI Splink -> Modèle Canonique -> FHIR R4 Validé"]
    end

    subgraph IOL["Couche d'Interopérabilité (OpenHIM, ADR D-06)"]
        HIM["OpenHIM Core (Auth client 401 + Audit médiation)\nCanal ^/fhir(/.*)?$"]
        CONS["OpenHIM Console (port 9000)"]
        MONGO["MongoDB (transactions & métriques)"]
        HIM --- MONGO
        CONS --- HIM
    end

    subgraph OPENHIE["Composants OpenHIE sur HAPI FHIR JPA R4 (PostgreSQL hapi_fhir)"]
        TS["Service Terminologique (TS)\nCodeSystem / ValueSet FR / ConceptMap"]
        FR["Registre des Formations (FR)\n236 Organization (MSHP->DRS->DPS->FOSA)\n185 Location géoréférencées"]
        CR["Registre Client (CR / MPI)\n1 000 TogoPatient maîtres (TG-MPI-...)"]
        SHR["Dossier Clinique Partagé (SHR)\nEncounter, Condition, Observation,\nProcedure, MedicationRequest, Immunization"]
    end

    subgraph HMIS["Système d'Information Sanitaire Agrégé (HMIS)"]
        DHIS_EXP["Exportateur DHIS2 (INV-04, 0 donnée patient)\ndhis2_data_value_sets.json & dhis2_adx_report.xml"]
        DHIS_SRV["Mock / Instance DHIS2 locale\n(/api/dataValueSets & /api/adx)"]
        DHIS_EXP --> DHIS_SRV
    end

    S1 --> P1
    S2 --> P1
    P1 -->|"--use-openhim (défaut, authentifié)"| HIM
    P1 -.->|"--direct-hapi (benchmark local)"| OPENHIE
    HIM -->|"Transactions PUT ordonnées (TS->FR->CR->SHR)"| OPENHIE
    P1 -->|"528 MeasureReport validés"| DHIS_EXP
```

---

## 2. Ordre de Chargement et Idempotence (ADR D-06)

Le chargeur `FhirTransactionLoader` (`src/loading/fhir_loader.py`) applique un séquencement strict garantissant l'absence de référence brisée sur HAPI FHIR et l'idempotence totale en cas de relance :

| Phase | Composant OpenHIE | Ressources FHIR R4 | Méthode HTTP | Volumétrie |
| :---: | :--- | :--- | :---: | ---: |
| **0** | Service Terminologique (TS) | `CodeSystem`, `ValueSet` FR, `ConceptMap` | `PUT /{type}/{id}` | 29 |
| **1** | Registre des Formations (FR) | `TogoOrganization` (4 niveaux), `TogoLocation` | `POST /` (Bundle `PUT`) | 421 |
| **2** | Registre Client (CR / MPI) | `TogoPatient` consolidés (Splink `TG-MPI-...`) | `POST /` (Bundle `PUT`) | 1 000 |
| **3** | Dossier Clinique Partagé (SHR) | `Encounter`, `Condition`, `Observation`, `Procedure`, `MedicationRequest`, `Immunization` | `POST /` (Bundle `PUT`) | 5 881 |
| **4** | Indicateurs Agrégés (HMIS) | `MeasureReport` (ségrégés `INV-04`) | `POST /` (Bundle `PUT`) | 528 |

### Double mode d'acheminement (ADR D-06)
- **Mode par défaut (`--use-openhim`)** : transit par le routeur OpenHIM (`http://localhost:5050/fhir`, canal `docker/openhim/openhim-channel-fhir.json`), authentification client `togo-fhir-pipeline` obligatoire (**HTTP 401** si absent ou invalide) et traçabilité de chaque transaction dans MongoDB.
- **Mode direct (`--direct-hapi`)** : accès direct à HAPI FHIR JPA (`http://localhost:8080/fhir`) pour les benchmarks de volumétrie ou le débogage local.

---

## 3. Scénario d'Échange Complet de Bout en Bout

```mermaid
sequenceDiagram
    autonumber
    participant CLI as Pipeline Batch (CLI Typer)
    participant HIM as OpenHIM Core (Canal FHIR)
    participant HAPI as HAPI FHIR JPA (TS/FR/CR/SHR)
    participant DHIS as API DHIS2 (Mock local)

    CLI->>HIM: GET /fhir/metadata (sans Auth)
    HIM-->>CLI: 401 Unauthorized (accès refusé sans authentification)

    CLI->>HIM: PUT /fhir/ConceptMap/cm-togo-local-to-icd10 (Auth Basic/Token)
    HIM->>HAPI: Relai authentifié + audit MongoDB
    HAPI-->>CLI: 201 Created (Service Terminologique initialisé)

    CLI->>HIM: POST /fhir (Transaction Bundle FR : Organization MSHP->Kara->Kozah->CMS Kara-Sud + Location)
    HIM->>HAPI: Relai PUT idempotent
    HAPI-->>CLI: 200 OK (transaction-response)

    CLI->>HIM: POST /fhir (Transaction Bundle CR : TogoPatient TG-MPI-...)
    HIM->>HAPI: Relai PUT idempotent
    HAPI-->>CLI: 200 OK

    CLI->>HIM: POST /fhir (Transaction Bundle SHR : Encounter, Observation 39.2 Cel + TDR POS, Condition B50.9, MedicationRequest P01BF01)
    HIM->>HAPI: Relai PUT idempotent
    HAPI-->>CLI: 200 OK

    CLI->>HIM: GET /fhir/Condition?patient=Patient/{uuid5} (vérification lecture/recherche)
    HIM->>HAPI: Relai recherche
    HAPI-->>CLI: 200 OK (Bundle searchset)

    CLI->>DHIS: POST /api/dataValueSets (5 280 indicateurs mensuels, 0 donnée patient INV-04)
    DHIS-->>CLI: 200 OK (ImportSummary status=SUCCESS)
    CLI->>DHIS: POST /api/adx (XML urn:ihe:qrph:adx:2015, 528 groupes mensuels)
    DHIS-->>CLI: 200 OK (ImportSummary status=SUCCESS)
```

---

## 4. English Summary

This document defines the **OpenHIE interoperability architecture** for the Togo FHIR Pipeline:
- **OpenHIM Core** mediates all default batch FHIR traffic (`--use-openhim`), enforcing client authentication (`HTTP 401` on unauthenticated calls) and transaction auditing, while `--direct-hapi` allows direct HAPI FHIR benchmarking (ADR D-06).
- Validated FHIR R4 resources are loaded idempotently (`PUT {ResourceType}/{uuid5}`) in strict topological order across the four OpenHIE components: **Terminology Service (TS)**, **Facility Registry (FR)**, **Client Registry / MPI (CR)**, and **Shared Health Record (SHR)**.
- Monthly district aggregates (`528 MeasureReport` resources = `5,280` indicator values, strictly segregated under `INV-04` with zero patient data) are exported and validated in both **DHIS2 `dataValueSets` JSON** and **IHE ADX XML** (`urn:ihe:qrph:adx:2015`), tested against a local mock DHIS2 API without writing to any public demo server.
