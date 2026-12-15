# Rapport ETL FHIR R4 vers OMOP CDM 5.4 (Étape 15)

## 1. Synthèse des Comptes OMOP CDM 5.4

- **Concordance comptes OMOP vs FHIR** : `CONFORME`
- **Intégrité référentielle SQL (16 clés étrangères)** : `CONFORME (0 orphelin)`
- **Étanchéité agrégats DHIS2 (`INV-04`)** : `5280` indicateurs isolés dans `gold_dhis2_indicators.parquet`, `0` fuite(s) dans les tables cliniques OMOP
- **Taux global de `concept_id = 0`** : **0.00%**

| Table OMOP (`cdm54`) | Lignes Chargées |
| :--- | ---: |
| `care_site` | 185 |
| `cdm_source` | 1 |
| `condition_occurrence` | 1302 |
| `drug_exposure` | 1607 |
| `location` | 88 |
| `measurement` | 1758 |
| `observation` | 0 |
| `observation_period` | 1000 |
| `person` | 1000 |
| `procedure_occurrence` | 12 |
| `visit_occurrence` | 1302 |

## 2. Couverture Conceptuelle et Pourcentage de Concept 0 par Domaine

| Domaine OMOP | Table | Total | Mappées (> 0) | Concept 0 | Taux Mappé (%) | % Concept 0 | Valeurs non appariées |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| **Condition** | `cdm54.condition_occurrence` | 1302 | 1302 | 0 | **100.00%** | **0.00%** | Aucune |
| **Measurement** | `cdm54.measurement` | 1758 | 1758 | 0 | **100.00%** | **0.00%** | Aucune |
| **Observation** | `cdm54.observation` | 0 | 0 | 0 | **100.00%** | **0.00%** | Aucune |
| **Drug** | `cdm54.drug_exposure` | 1607 | 1607 | 0 | **100.00%** | **0.00%** | Aucune |
| **Procedure** | `cdm54.procedure_occurrence` | 12 | 12 | 0 | **100.00%** | **0.00%** | Aucune |

## 3. Audit d'Intégrité Référentielle (Clés Étrangères)

| Contrôle FK | Orphelins | Statut |
| :--- | ---: | :---: |
| `care_site.location_id -> location` | 0 | PASS |
| `person.location_id -> location` | 0 | PASS |
| `person.care_site_id -> care_site` | 0 | PASS |
| `observation_period.person_id -> person` | 0 | PASS |
| `visit_occurrence.person_id -> person` | 0 | PASS |
| `visit_occurrence.care_site_id -> care_site` | 0 | PASS |
| `condition_occurrence.person_id -> person` | 0 | PASS |
| `condition_occurrence.visit_occurrence_id -> visit_occurrence` | 0 | PASS |
| `measurement.person_id -> person` | 0 | PASS |
| `measurement.visit_occurrence_id -> visit_occurrence` | 0 | PASS |
| `observation.person_id -> person` | 0 | PASS |
| `observation.visit_occurrence_id -> visit_occurrence` | 0 | PASS |
| `drug_exposure.person_id -> person` | 0 | PASS |
| `drug_exposure.visit_occurrence_id -> visit_occurrence` | 0 | PASS |
| `procedure_occurrence.person_id -> person` | 0 | PASS |
| `procedure_occurrence.visit_occurrence_id -> visit_occurrence` | 0 | PASS |
