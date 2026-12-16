# Fiche de Données (Datasheet for Datasets) : Exports IA `fhir-pipeline` Togo

> **AVERTISSEMENT ÉTHIQUE ET RÉGLEMENTAIRE (`VAL-008`)** : 100 % des enregistrements de ce jeu de données sont **entièrement synthétiques**. Aucune donnée clinique réelle de patients togolais n'a été collectée ni utilisée. Ce jeu de données est destiné exclusivement à la recherche méthodologique, au prototypage technique et à l'enseignement en informatique de santé.

---

## 1. Motivation et Origine Synthétique

- **Objectif** : fournir des tables analytiques prêtes pour l'apprentissage automatique (Apache Parquet prioritaire + miroir CSV) issues de bout en bout du pipeline d'interopérabilité santé Togo (`Raw -> Bronze -> Silver -> MPI Splink -> Canonique -> HL7 FHIR R4 -> OMOP CDM 5.4 -> Export IA`).
- **Origine des données** : cohorte synthétique déterministe (`--seed 42`) générée à l'Étape 3 selon les profils épidémiologiques publics du Togo (6 régions sanitaires, 44 districts, 185 formations sanitaires publiques, 9 pathologies prioritaires, calendrier vaccinal PEV), dégradée à 15 % (Étape 4), nettoyée (Étape 7), dédoublonnée par MPI Splink (Étape 8), validée FHIR R4 Togo (Étapes 11-13) puis transformée en OMOP CDM 5.4 (Étapes 15-16).
- **Qualité de la source OMOP CDM 5.4 (Étape 16)** : **31/37 PASS** (83.78% brut), **6 FAIL_JUSTIFIED**, **0 FAIL bloquant** (taux ajusté : **100.00%**, moteur `duckdb_kahn`).
- **Financement et créateur** : projet open-source `fhir-pipeline` (licence code Apache-2.0, données synthétiques ouvertes).

## 2. Composition et Séparation Variables Explicatives / Cibles

Afin de prévenir toute fuite de cible (*data leakage*), les variables explicatives (`*_features`) et les cibles prédictives (`*_targets`) sont physiquement séparées dans des fichiers distincts reliés uniquement par leur pseudonyme HMAC (`visit_pseudo_id` ou `patient_pseudo_id`). Aucun code diagnostic CIM-10/SNOMED n'est présent dans les tables `*_features`.

- **Cohorte patient (`patient_features` / `patient_targets`)** : **1000** patients uniques (`21` colonnes explicatives, `5` colonnes cibles).
- **Cohorte séjour (`visit_features` / `visit_targets`)** : **1302** séjours cliniques (`25` colonnes explicatives, `5` colonnes cibles).
- **Validation de schéma** : 100 % des 10 tables exportées (6 tables OMOP pseudonymisées + 4 tables ML dénormalisées) sont validées par contrats **Pandera (`strict=True`)**.

### Inventaire des Tables Exportées

| Table | Catégorie | Lignes | Colonnes | Parquet | Miroir CSV | Pandera |
| :--- | :--- | ---: | ---: | :--- | :--- | :---: |
| `person_pseudo` | `omop_table` | 1000 | 6 | `omop_tables/person_pseudo.parquet` | - | **PASS** |
| `visit_occurrence_pseudo` | `omop_table` | 1302 | 8 | `omop_tables/visit_occurrence_pseudo.parquet` | - | **PASS** |
| `condition_occurrence_pseudo` | `omop_table` | 1302 | 7 | `omop_tables/condition_occurrence_pseudo.parquet` | - | **PASS** |
| `measurement_pseudo` | `omop_table` | 1758 | 9 | `omop_tables/measurement_pseudo.parquet` | - | **PASS** |
| `drug_exposure_pseudo` | `omop_table` | 1607 | 7 | `omop_tables/drug_exposure_pseudo.parquet` | - | **PASS** |
| `procedure_occurrence_pseudo` | `omop_table` | 12 | 5 | `omop_tables/procedure_occurrence_pseudo.parquet` | - | **PASS** |
| `visit_features` | `ml_denormalized` | 1302 | 25 | `visit_features.parquet` | `visit_features.csv` | **PASS** |
| `visit_targets` | `ml_denormalized` | 1302 | 5 | `visit_targets.parquet` | `visit_targets.csv` | **PASS** |
| `patient_features` | `ml_denormalized` | 1000 | 21 | `patient_features.parquet` | `patient_features.csv` | **PASS** |
| `patient_targets` | `ml_denormalized` | 1000 | 5 | `patient_targets.parquet` | `patient_targets.csv` | **PASS** |

### Complétude des Mesures Physiologiques dans `visit_features`

| Variable explicative | Libellé clinique | Valeurs présentes | Taux manquant (%) |
| :--- | :--- | ---: | ---: |
| `temp_cel_mean` | Température corporelle (Cel) | 525/1302 | 59.68% |
| `resp_rate_mean` | Fréquence respiratoire (/min) | 357/1302 | 72.58% |
| `sbp_mmhg_mean` | Pression artérielle systolique (mmHg) | 100/1302 | 92.32% |
| `dbp_mmhg_mean` | Pression artérielle diastolique (mmHg) | 100/1302 | 92.32% |
| `gestational_age_wk_mean` | Âge gestationnel (semaines) | 85/1302 | 93.47% |
| `fasting_glucose_gl_mean` | Glycémie à jeun (g/L) | 44/1302 | 96.62% |
| `muac_mm_mean` | Périmètre brachial MUAC (mm) | 19/1302 | 98.54% |

## 3. Distributions Épidémiologiques Togolaises

### 3.1 Démographie (`patient_features`)

| Stratification | Effectif | Part (%) |
| :--- | ---: | ---: |
| Genre Masculin (`M`) | 507 | 50.70% |
| Genre Féminin (`F`) | 493 | 49.30% |
| Tranche d'âge `0-4` ans | 133 | 13.30% |
| Tranche d'âge `5-14` ans | 247 | 24.70% |
| Tranche d'âge `15-24` ans | 199 | 19.90% |
| Tranche d'âge `25-49` ans | 284 | 28.40% |
| Tranche d'âge `50-64` ans | 89 | 8.90% |
| Tranche d'âge `65+` ans | 48 | 4.80% |

### 3.2 Répartition Géographique (6 Régions Sanitaires du Togo)

| Région sanitaire | Patients | Part (%) |
| :--- | ---: | ---: |
| Grand Lomé (`TG-LOM`) | 299 | 29.90% |
| Plateaux (`TG-PLA`) | 266 | 26.60% |
| Maritime (`TG-MAR`) | 151 | 15.10% |
| Kara (`TG-KAR`) | 112 | 11.20% |
| Savanes (`TG-SAV`) | 112 | 11.20% |
| Centrale (`TG-CEN`) | 60 | 6.00% |

### 3.3 Niveau de Formation Sanitaire (`visit_features`)

| Niveau pyramide sanitaire | Séjours | Part (%) |
| :--- | ---: | ---: |
| `USP` | 638 | 49.00% |
| `CMS` | 292 | 22.43% |
| `UNKNOWN` | 210 | 16.13% |
| `CHR` | 114 | 8.76% |
| `CHU` | 48 | 3.69% |

### 3.4 Équilibre des Variables Cibles (`visit_targets` et `patient_targets`)

| Cible | Niveau | Positifs (`1`) | Prévalence (%) |
| :--- | :--- | ---: | ---: |
| `target_hospitalized` (Hospitalisation `9201`) | Séjour | 209/1302 | 16.05% |
| `target_malaria` (Paludisme `B50.*`) | Séjour | 525/1302 | 40.32% |
| `target_ira` (IRA / Pneumonie `J18.9`) | Séjour | 357/1302 | 27.42% |
| `target_any_hospitalization` | Patient | 202/1000 | 20.20% |
| `target_chronic_ncd` (HTA / Diabète) | Patient | 132/1000 | 13.20% |
| `target_infectious_burden` (>= 1 pathologie infectieuse) | Patient | 873/1000 | 87.30% |
| `target_poly_visit` (>= 2 séjours) | Patient | 247/1000 | 24.70% |

#### Répartition multiclasse `target_primary_condition_group` (Séjours)

| Groupe pathologique cible | Séjours | Part (%) |
| :--- | ---: | ---: |
| `Malaria` | 525 | 40.32% |
| `IRA` | 357 | 27.42% |
| `Diarrhea` | 127 | 9.75% |
| `HTA` | 100 | 7.68% |
| `Maternal` | 85 | 6.53% |
| `Diabetes` | 44 | 3.38% |
| `TB` | 25 | 1.92% |
| `HIV` | 20 | 1.54% |
| `Malnutrition` | 19 | 1.46% |

## 4. Pseudonymisation, Généralisation et Mesures de Confidentialité (`VAL-005`)

- **Algorithme de pseudonymisation** : `HMAC-SHA256` tronqué à 32 caractères hexadécimaux (`^[0-9a-f]{32}$`), clé secrète `PSEUDONYMIZATION_SALT` (>= 32 octets, stockée hors dépôt dans `.env`, avec garde-fou bloquant en `ENVIRONMENT=production`).
- **Suppression totale des identifiants directs** : 0 colonne interdite (`person_id`, `person_source_value` / `TG-MPI-*`, noms, prénoms, téléphones, `care_site_name`, `birth_datetime`, `year_of_birth`, dates exactes `YYYY-MM-DD`, codes districts `TG-*-*`, textes libres `sig` / `lot_number`).
- **Généralisation des quasi-identifiants** :
  - Âge : 6 tranches (`0-4`, `5-14`, `15-24`, `25-49`, `50-64`, `65+` plafonné).
  - Dates cliniques : généralisées au mois (`YYYY-MM`) et au trimestre (`YYYY-Q#`) + durée relative (`length_of_stay_days`).
  - Localisation : généralisée aux 6 grandes régions sanitaires (suppression du district et des coordonnées GPS).
  - Établissement : généralisé au niveau de pyramide sanitaire (`CHU`, `CHR`, `CMS`, `USP`).
- **Audit anti-fuite automatisé** : **CONFORME (0 fuite)** sur `10` tables et `98` colonnes.
- **k-anonymat empirique sur `(gender_code, age_group, health_region_code)`** : `k_min = 1`, `k_médian = 11.0` patients par classe d'équivalence.

## 5. Limites et Biais Connus

1. **Origine synthétique et corrélations idéalisées** : les mesures cliniques sont générées par cohorte pathologique (par exemple, les mesures de température sont concentrées dans `[38.5, 40.2] °C` pour les épisodes fébriles et la pression artérielle dans `[145, 185] / [92, 115] mmHg` pour la cohorte HTA). Un modèle entraîné directement sur ce jeu obtiendra des métriques artificiellement élevées non transposables en clinique réelle.
2. **Biais temporel intra-2025 sur les nourrissons (`DQD-PLAU-002`)** : identifié lors de l'Étape 16, environ 3,98 % des événements cliniques/vaccinations 2025 surviennent avant le jour exact de naissance tiré indépendamment dans l'année 2025 dans `data/truth/` (0 % avant `year_of_birth`). La généralisation par tranche d'âge (`0-4`) et mois/trimestre atténue ce biais sans l'effacer dans la source.
3. **Valeurs manquantes structurelles (MNAR)** : la majorité des mesures biologiques ne sont enregistrées que lorsqu'elles sont cliniquement indiquées (ex. âge gestationnel uniquement pour la cohorte maternelle, MUAC pour la malnutrition pédiatrique, glycémie pour le diabète). Les algorithmes doivent traiter la présence d'une mesure comme informative.
4. **Absence d'attributs ethniques/raciaux et de praticiens** : `race_concept_id`, `ethnicity_concept_id` et `provider_id` ne figurent pas dans les exports (Loi togolaise n° 2019-014 et périmètre des sources).
5. **Exclusion stricte des agrégats DHIS2 (`INV-04`)** : les 5 280 indicateurs DHIS2 restent isolés dans `data/gold/omop/gold_dhis2_indicators.parquet` et ne sont jamais mélangés aux tables individuelles patient/séjour.

## 6. Usages Recommandés et Usages Déconseillés

### Usages recommandés
- Validation de pipelines MLOps, tests d'ingestion Parquet/CSV et vérification de contrats Pandera.
- Prototypage pédagogique de modèles tabulaires de santé publique (classification binaire/multiclasse, calibration, gestion des données manquantes MNAR).
- Benchmark de méthodes d'anonymisation, d'audit d'équité régionale et de reproductibilité scientifique.

### Usages strictement déconseillés (hors périmètre)
- **Aide à la décision clinique réelle ou diagnostic médical** : formellement interdit (données synthétiques non validées cliniquement).
- **Estimation épidémiologique officielle du Togo** : les prévalences reflètent un générateur synthétique et ne sauraient remplacer les rapports officiels du Ministère de la Santé (MSHP).
- **Tentative de ré-identification ou chaînage avec des bases externes** : contraire à l'éthique du projet et à la Loi n° 2019-014.
- **Déploiement en production sur données réelles sans validation humaine `VAL-005`** : un audit DPO formel (Zone sensible #3) et une rotation de sel HSM/KMS sont obligatoires avant tout passage sur données réelles.

## 7. Maintenance, Gouvernance et Licences

- **Gouvernance des zones sensibles** : `VAL-005` (pseudonymisation et généralisation IA, Zone sensible #3) est consigné dans `docs/journal/A_VALIDER.md` en attente de validation formelle par le DPO pour tout usage hors données synthétiques.
- **Cadre réglementaire visé** : Loi togolaise n° 2019-014 du 29 octobre 2019 relative à la protection des données à caractère personnel, Convention de Malabo (Union Africaine) et principes RGPD (minimisation, pseudonymisation).
- **Reproductibilité** : cette fiche se régénère de manière déterministe par les commandes `uv run pipeline export-ai generate && uv run pipeline export-ai datasheet`.
- **Licences** : code source sous licence Apache-2.0 ; données synthétiques et documentation mises à disposition à des fins ouvertes de recherche et d'enseignement.
