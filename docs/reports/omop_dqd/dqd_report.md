# Rapport Qualité OMOP CDM 5.4 : Achilles & Data Quality Dashboard (Étape 16)

## 1. Synthèse Exécutive

- **Moteur exécuté** : `duckdb_kahn` (transparent : exécution SQL DuckDB autonome ; conteneur officiel R OHDSI fourni dans `docker/ohdsi/` pour exécution PostgreSQL)
- **Entrepôt audité** : `data/gold/omop/omop_cdm.duckdb`
- **Contrôles DQD exécutés (cadre de Kahn)** : **37**
- **Contrôles réussis (`PASS`)** : **31 / 37** (**83.78%** brut)
- **Échecs contextuels justifiés (`FAIL_JUSTIFIED`)** : **6** (documentés ci-dessous et dans `config/omop_dqd_rules.yaml`)
- **Échecs bloquants non justifiés (`FAIL`)** : **0**
- **Taux de réussite ajusté (conformes + exceptions documentées)** : **100.00%**

### Synthèse par Catégorie du Cadre de Kahn

| Catégorie Kahn | Total | PASS | FAIL_JUSTIFIED | FAIL (Bloquant) | Taux Brut (%) | Taux Ajusté (%) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Conformance** | 12 | 12 | 0 | 0 | 100.00% | **100.00%** |
| **Completeness** | 12 | 7 | 5 | 0 | 58.33% | **100.00%** |
| **Plausibility** | 13 | 12 | 1 | 0 | 92.31% | **100.00%** |
| **TOTAL** | **37** | **31** | **6** | **0** | **83.78%** | **100.00%** |

## 2. Liste des Échecs Justifiés (`FAIL_JUSTIFIED`)

| ID | Contrôle | Catégorie | Table / Champ | Violation (%) | Justification | Référence |
| :--- | :--- | :--- | :--- | ---: | :--- | :--- |
| `DQD-COMP-005` | `measureObservationTableCompleteness` | Completeness | `observation` (`*`) | 100.00% (1/1) | La table cdm54.observation contient 0 ligne car 100 % des constantes vitales et analyses biologiques du jeu de données togolais relèvent du domaine Athena Measurement (routage validé à l'Étape 15). | technique.md (Étape 15) / config/omop_mapping_rules.yaml |
| `DQD-COMP-009` | `measurePersonRaceCompleteness` | Completeness | `person` (`race_concept_id`) | 100.00% (1000/1000) | race_concept_id vaut 0 pour 100 % des patients : la collecte de la race est non pertinente et encadrée dans le contexte légal et éthique togolais (Loi n° 2019-014 relative à la protection des données à caractère personnel). | Loi togolaise n° 2019-014 / docs/journal/DECISIONS.md |
| `DQD-COMP-010` | `measurePersonEthnicityCompleteness` | Completeness | `person` (`ethnicity_concept_id`) | 100.00% (1000/1000) | ethnicity_concept_id vaut 0 pour 100 % des patients : la collecte de l'ethnie n'est pas présente dans les dossiers cliniques sources et reste proscrite par principe de minimisation (Loi n° 2019-014). | Loi togolaise n° 2019-014 / docs/journal/DECISIONS.md |
| `DQD-COMP-011` | `measureProviderIdCompleteness` | Completeness | `visit / condition / drug` (`provider_id`) | 100.00% (4211/4211) | provider_id est NULL sur les tables cliniques car aucun registre de praticiens (Practitioner) n'est inclus dans les 4 sources synthétiques du périmètre projet. | technique.md (Étapes 2, 11 et 15) |
| `DQD-COMP-012` | `athenaVocabularyFullCoverage` | Completeness | `vocab.concept` (`concept_id`) | 98.89% (9889/10000) | vocab.concept embarque le vocabulaire synthétique autonome Athena Togo (concepts cliniques prioritaires + concepts structurels OMOP) au lieu du catalogue Athena complet (> 5 millions de concepts) afin de garantir une exécution reproductible sans réseau. | ADR D-09 (docs/journal/DECISIONS.md) / terminology/sample_vocabularies.parquet |
| `DQD-PLAU-002` | `plausibleAfterExactBirthDate` | Plausibility | `ALL_CLINICAL` (`*_date >= person.birth_datetime`) | 3.98% (238/5981) | Des événements cliniques et vaccinations PEV de 2025 surviennent avant le jour/mois exact de birth_datetime pour une fraction de nourrissons nés en 2025 (0 violation sur l'année de naissance year_of_birth). Ce biais provient du tirage indépendant des dates 2025 dans la vérité terrain synthétique immuable data/truth/. | AGENT.md §2 (immutabilité de data/truth/) / Étape 3 |

## 3. Caractérisation Descriptive Achilles

- **Source CDM** : `Togo Synthetic FHIR-to-OMOP Pipeline` (`v5.4`)
- **Population totale (`analysis_id = 1`)** : **1000** patients
- **Analyses Achilles exécutées** : **21** (`181` strates de comptage + `9` distributions statistiques)

### 3.1 Démographie et Types de Séjours

| Stratification | Effectif |
| :--- | ---: |
| Genre : Masculin (8507) | 507 |
| Genre : Féminin (8532) | 493 |
| Séjour : Hospitalisation (9201) | 209 |
| Séjour : Consultation ambulatoire (9202) | 1093 |

### 3.2 Pyramide des Âges

| Tranche d'âge | Patients |
| :--- | ---: |
| 0-4 ans | 133 |
| 5-14 ans | 247 |
| 15-24 ans | 199 |
| 25-49 ans | 284 |
| 50-64 ans | 89 |
| 65+ ans | 48 |

### 3.3 Pathologies Principales (`condition_occurrence`, analyses 400/401)

| Concept ID | Libellé OMOP | Code Source | Occurrences | Patients |
| ---: | :--- | :--- | ---: | ---: |
| `435308` | Malaria | `B50.9` | 426 | 426 |
| `255848` | Pneumonia | `J18.9` | 357 | 357 |
| `196523` | Diarrhea | `A09.0` | 127 | 127 |
| `320128` | Essential hypertension | `I10` | 100 | 100 |
| `4148906` | Plasmodium falciparum infection | `B50.0` | 99 | 99 |
| `4216356` | Antenatal care | `Z34.0` | 73 | 73 |
| `201826` | Type 2 diabetes mellitus | `E11.9` | 44 | 44 |
| `253954` | Pulmonary tuberculosis | `A15.0` | 25 | 25 |
| `439727` | Human immunodeficiency virus infection | `B24` | 20 | 20 |
| `4323448` | Moderate protein-calorie malnutrition | `E44.0` | 19 | 19 |
| `4066440` | Normal delivery | `O80` | 12 | 12 |

### 3.4 Distributions Numériques des Mesures (`analysis_id = 1815`)

| Concept ID | Mesure | Unité | N | Min | P25 | Médiane | P75 | Max | Moyenne |
| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `3020891` | Body temperature | `Cel` | 525 | 38.50 | 39.00 | 39.40 | 39.80 | 40.20 | 39.38 |
| `3024171` | Respiratory rate | `{breaths}/min` | 357 | 28.00 | 33.00 | 38.00 | 43.00 | 48.00 | 38.08 |
| `3004249` | Systolic blood pressure | `mm[Hg]` | 100 | 145.00 | 153.00 | 161.00 | 175.00 | 185.00 | 163.21 |
| `3012888` | Diastolic blood pressure | `mm[Hg]` | 100 | 92.00 | 99.75 | 104.00 | 108.25 | 115.00 | 103.91 |
| `3006322` | Gestational age | `wk` | 85 | 12.00 | 22.00 | 29.00 | 36.00 | 39.00 | 28.38 |
| `3004502` | Fasting glucose [Mass/volume] in Serum or Plasma | `g/L` | 44 | 1.43 | 1.74 | 1.94 | 2.25 | 2.48 | 1.97 |
| `40760447` | Mid-upper arm circumference | `mm` | 19 | 115.10 | 118.20 | 120.90 | 122.65 | 123.70 | 120.31 |

## 4. Détail Intégral des Contrôles DQD (Cadre de Kahn)

| ID | Catégorie | Sous-catégorie | Contexte | Contrôle | Table | Violations | Seuil (%) | Statut |
| :--- | :--- | :--- | :--- | :--- | :--- | ---: | ---: | :---: |
| `DQD-CONF-001` | Conformance | Relational | Verification | `foreignKeyExists` | `ALL_CLINICAL` | 0/16 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-002` | Conformance | Relational | Verification | `isPrimaryKey` | `ALL_CLINICAL` | 0/8254 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-003` | Conformance | Value | Verification | `cdmSourceConformance` | `cdm_source` | 0/1 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-004` | Conformance | Value | Verification | `isRequired` | `ALL_CLINICAL` | 0/7981 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-005` | Conformance | Value | Verification | `isStandardValidGenderConcept` | `person` | 0/1000 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-006` | Conformance | Value | Verification | `isStandardValidVisitConcept` | `visit_occurrence` | 0/1302 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-007` | Conformance | Value | Verification | `isStandardValidTypeConcept` | `ALL_CLINICAL` | 0/6981 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-008` | Conformance | Value | Validation | `conceptForeignKeyInVocab` | `ALL_CLINICAL` | 0/15720 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-009` | Conformance | Value | Validation | `dhis2AggregateIsolationInv04` | `ALL_CLINICAL` | 0/3060 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-010` | Conformance | Computational | Verification | `plausibleStartBeforeEnd` | `ALL_CLINICAL` | 0/5223 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-011` | Conformance | Computational | Verification | `yearOfBirthMatchesBirthDatetime` | `person` | 0/1000 (0.00%) | 0.0% | **PASS** |
| `DQD-CONF-012` | Conformance | Computational | Verification | `drugTypeConceptEhrEncounter` | `drug_exposure` | 0/1607 (0.00%) | 0.0% | **PASS** |
| `DQD-COMP-001` | Completeness | Table | Verification | `personObservationPeriodCompleteness` | `person / observation_period` | 0/1000 (0.00%) | 0.0% | **PASS** |
| `DQD-COMP-002` | Completeness | Table | Verification | `measureVisitTableCompleteness` | `visit_occurrence` | 0/1302 (0.00%) | 0.0% | **PASS** |
| `DQD-COMP-003` | Completeness | Table | Verification | `measureConditionAndMeasurementCompleteness` | `condition_occurrence / measurement` | 0/2 (0.00%) | 0.0% | **PASS** |
| `DQD-COMP-004` | Completeness | Table | Verification | `measureDrugAndProcedureCompleteness` | `drug_exposure / procedure_occurrence` | 0/2 (0.00%) | 0.0% | **PASS** |
| `DQD-COMP-005` | Completeness | Table | Verification | `measureObservationTableCompleteness` | `observation` | 1/1 (100.00%) | 0.0% | **FAIL_JUSTIFIED** |
| `DQD-COMP-006` | Completeness | Mapping | Validation | `standardConceptRecordCompletenessConditionProcedure` | `condition_occurrence / procedure_occurrence` | 0/1314 (0.00%) | 5.0% | **PASS** |
| `DQD-COMP-007` | Completeness | Mapping | Validation | `standardConceptRecordCompletenessMeasurementDrug` | `measurement / drug_exposure` | 0/3365 (0.00%) | 5.0% | **PASS** |
| `DQD-COMP-008` | Completeness | Field | Verification | `measureUnitCompleteness` | `measurement` | 0/1230 (0.00%) | 0.0% | **PASS** |
| `DQD-COMP-009` | Completeness | Field | Verification | `measurePersonRaceCompleteness` | `person` | 1000/1000 (100.00%) | 5.0% | **FAIL_JUSTIFIED** |
| `DQD-COMP-010` | Completeness | Field | Verification | `measurePersonEthnicityCompleteness` | `person` | 1000/1000 (100.00%) | 5.0% | **FAIL_JUSTIFIED** |
| `DQD-COMP-011` | Completeness | Field | Verification | `measureProviderIdCompleteness` | `visit / condition / drug` | 4211/4211 (100.00%) | 5.0% | **FAIL_JUSTIFIED** |
| `DQD-COMP-012` | Completeness | Vocabulary | Validation | `athenaVocabularyFullCoverage` | `vocab.concept` | 9889/10000 (98.89%) | 0.0% | **FAIL_JUSTIFIED** |
| `DQD-PLAU-001` | Plausibility | Temporal | Verification | `plausibleAfterBirthYear` | `ALL_CLINICAL` | 0/5981 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-002` | Plausibility | Temporal | Verification | `plausibleAfterExactBirthDate` | `ALL_CLINICAL` | 238/5981 (3.98%) | 0.0% | **FAIL_JUSTIFIED** |
| `DQD-PLAU-003` | Plausibility | Temporal | Verification | `plausibleBeforeReleaseDate` | `ALL_CLINICAL` | 0/5981 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-004` | Plausibility | Temporal | Verification | `measureEventsWithinObservationPeriod` | `ALL_CLINICAL` | 0/5981 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-005` | Plausibility | Atemporal | Validation | `plausibleValueRange_8310-5` | `measurement` | 0/525 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-006` | Plausibility | Atemporal | Validation | `plausibleValueRange_8480-6` | `measurement` | 0/100 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-007` | Plausibility | Atemporal | Validation | `plausibleValueRange_8462-4` | `measurement` | 0/100 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-008` | Plausibility | Atemporal | Validation | `plausibleValueRange_9279-1` | `measurement` | 0/357 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-009` | Plausibility | Atemporal | Validation | `plausibleValueRange_1558-6` | `measurement` | 0/44 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-010` | Plausibility | Atemporal | Validation | `plausibleValueRange_11884-4` | `measurement` | 0/85 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-011` | Plausibility | Atemporal | Validation | `plausibleValueRange_56072-2` | `measurement` | 0/19 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-012` | Plausibility | Atemporal | Validation | `plausibleBloodPressureAndAge` | `measurement / person` | 0/1100 (0.00%) | 0.0% | **PASS** |
| `DQD-PLAU-013` | Plausibility | Atemporal | Validation | `plausibleGenderObstetricInv02` | `procedure_occurrence / condition_occurrence` | 0/97 (0.00%) | 0.0% | **PASS** |
