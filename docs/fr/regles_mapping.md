# Référentiel des Règles de Nettoyage, de Rapprochement et de Mapping (Bout en Bout)

> **Avis Éthique** : 100 % des données traitées par ces règles sont algorithmiquement synthétiques (`seed = 42`). Aucune donnée réelle de patient n'est manipulée.

Ce document décrit de façon exhaustive l'ensemble des règles déclaratives et algorithmes de transformation exécutés par `fhir-pipeline` à travers les couches du Lakehouse Medallion : **Bronze -> Silver -> MPI Splink -> Modèle Canonique -> Terminologie 3 niveaux -> HL7 FHIR R4 Togo -> OMOP CDM 5.4 -> Exports IA Parquet/CSV**.

---

## 1. Principes Transversaux d'Ingénierie (`AGENT.md` §2)

1. **Immuabilité de `data/raw/` (`INV-01`)** : aucune modification ni suppression sur les fichiers sources bruts ; vérification d'intégrité par empreinte SHA-256.
2. **Traçabilité unitaire de bout en bout** : chaque ligne et chaque ressource générée conserve `source_file`, `source_row` (ou `source_id`), `ingested_at` et `content_hash`.
3. **Déterminisme et idempotence** : identifiants FHIR et MPI dérivés par **UUID v5** déterministe ; aucun `uuid4`, aucune horloge système non figée dans la logique métier (`T(T(x)) == T(x)`).
4. **Zéro décision clinique silencieuse** : toute correspondance terminologique ou géographique sous le seuil de confiance reçoit le statut `"à revoir"` (ou `concept_id = 0` en OMOP) et ne fait jamais l'objet d'une promotion implicite.
5. **Quarantaine explicite sans perte silencieuse** : tout enregistrement violant un contrat structurel ou clinique est isolé dans `data/quarantine/` avec un code motif normalisé (`acceptés + quarantaine == entrée`).

---

## 2. Catalogue des Règles de Nettoyage Silver (`config/cleaning_rules.yaml` - Étape 7)

Chaque modification cellulaire effectuée par `CleaningEngine` est enregistrée dans `data/silver/cleaning_audit_log.parquet` (`table_name`, `source_row`, `column_name`, `original_value`, `cleaned_value`, `rule_applied`, `timestamp`). Sur la cohorte nominale (`N = 1 000`), **3 363 cellules** sont réparées et journalisées.

| Identifiant | Catégorie | Colonnes Cibles | Logique de Transformation & Gouvernance |
| :--- | :--- | :--- | :--- |
| `RULE-DATE-001` | Dates | `birth_date`, `start_date`, `end_date`, `onset_date`, `prescribed_date`, `occurrence_date` | Conversion multi-formats (`JJ/MM/AAAA`, `JJ-MM-AA`, `AAAA.MM.JJ`, compact) vers **ISO 8601 (`AAAA-MM-JJ`)** avec année pivot à 2 chiffres (`<= 25 -> 20AA`, `> 25 -> 19AA`). |
| `RULE-DATE-002` | Dates (`VAL-003`) | `patients.birth_date` | Conversion des âges approximatifs textuels (*"environ 40 ans"*, *"~ 68 ans"*, *"né vers 2022"*) au **1er juillet** de l'année déduite (`AAAA-07-01`) avec marquage `age_precision = "approximate-year"`. |
| `RULE-NAME-001` | Identité | `family_name`, `given_name` | Normalisation Unicode **NFC**, suppression des espaces multiples, mise en majuscules du patronyme (`KOUDJO-ÉWÉ`) et casse titre du prénom (`Afi Séna`). |
| `RULE-NAME-002` | Identité | `family_name`, `given_name` | Détection et réparation des concaténations/duplications où le prénom préfixe le nom de famille (ex. `Dzifa SANVEE` avec prénom `Dzifa` -> patronyme `SANVEE`). |
| `RULE-ENCO-001` | Encodage | `family_name`, `given_name`, `address_city`, `facility_name`, `reason_display`, `icd10_display` | Réparation déterministe des corruptions Mojibake UTF-8 décodées en Latin-1 / CP1252 (`LomÃ©` -> `Lomé`, `HÃ´pital` -> `Hôpital`). |
| `RULE-MEAS-001` | Mesures | `value_string`, `value_numeric`, `value_quantity` | Conversion de la virgule décimale francophone (`38,9` -> `38.9`) avant typage flottant. |
| `RULE-MEAS-002` | Unités UCUM (`VAL-007`) | `value_unit`, `value_numeric` | Normalisation UCUM stricte (`°C -> Cel`, `mmHg -> mm[Hg]`). **Sécurité clinique tension artérielle** (`LOINC 8480-6` / `8462-4`) : une saisie en `cmHg` (ex. `16 cmHg`) est convertie en `160.0 mm[Hg]`. Conversion de glycémie `g/L <-> mmol/L` (facteur `5.551`). |
| `RULE-CLIN-001` | Clinique | `reason_display`, `icd10_display`, `snomed_display` | Suppression du suffixe `(forme libre)` et expansion des abréviations médicales francophones (`palu -> Paludisme`, `HTA -> Hypertension artérielle`, `IRA -> Infection respiratoire aiguë`, `GEA -> Gastro-entérite aiguë`, `TB -> Tuberculose`). |
| `RULE-FACI-001` | Géographie (`VAL-009`) | `facility_name` | Réconciliation floue (`rapidfuzz.fuzz.token_sort_ratio`, seuil `80.0 %`) contre le référentiel national `togo_health_geography.parquet` (185 FOSA, 44 districts, 6 régions). Tout score `< 80 %` est marqué `"à revoir"`. |
| `RULE-SENT-001` | Sentinelles | `phone_number`, `quantity`, `value_numeric`, `duration_days`, `address_city` | Conversion des valeurs sentinelles numériques (`-1`, `999`, `-999`, `9999`) et textuelles (`NA`, `ND`, `N/A`, `INCONNU`, `?`, `NULL`, `MISSING`) en valeur manquante typée (`None` / `pd.NA`). |

---

## 3. Rapprochement Probabiliste des Patients - MPI Splink (`src/matching/` - Étape 8)

Le moteur **Splink 5** sur **DuckDB** déduplique `data/silver/patients.parquet` vers `data/silver/patient_mpi_linkage.parquet` sans modifier la couche Silver (`INV-01`).

- **Règles de blocage** : (1) égalité du téléphone nettoyé, (2) couple `(family_name, address_region_code)`, (3) clé phonétique + fenêtre d'année de naissance `+- 1 an`.
- **Seuils décisionnels à 3 niveaux (`VAL-004`)** :
  - `match_probability >= 0.95` (`AUTO_MERGE`) : fusion automatique dans le même cluster MPI.
  - `0.70 <= match_probability < 0.95` (`HUMAN_REVIEW`) : orientation vers revue humaine sans fusion automatique.
  - `match_probability < 0.70` (`DISTINCT`) : dossiers maintenus séparés.
- **Invariants appliqués** :
  - `INV-02` (veto biologique trans-sexe) : interdiction absolue de fusionner deux dossiers de sexes biologiques opposés (`male` vs `female`), quelle que soit la probabilité lexicale.
  - `INV-03` (identifiant maître déterministe) : `mpi_id = TG-MPI-{UUIDv5(NAMESPACE, min(source_patient_ids))}`, indépendant de l'ordre des lignes.

---

## 4. Modèle Canonique Métier Pydantic v2 (`src/canonical_model/` - Étape 9)

Les 9 entités pivots (`CanonicalPatient`, `CanonicalFacility`, `CanonicalEncounter`, `CanonicalCondition`, `CanonicalObservation`, `CanonicalMedication`, `CanonicalImmunization`, `CanonicalPregnancy`, `CanonicalAggregateIndicator`) appliquent `strict=True`, `extra="forbid"` et `frozen=True`.

- **Contrôles bloquants routés vers `data/quarantine/canonical_quarantine.parquet`** :
  - `VAL_ERR_CLINICAL_CONSISTENCY` : rejet de toute grossesse ou procédure obstétricale associée à un patient `gender == "male"` (`INV-02`).
  - `VAL_ERR_PYDANTIC` : observation dépourvue simultanément de résultat numérique (`value_numeric`) et qualitatif (`value_string`) après purge des sentinelles (42 observations TDR incomplètes isolées sur la cohorte nominale).
  - `VAL_ERR_INVALID_REFERENCE` / `VAL_ERR_GEOGRAPHY` : référence de structure ou de patient introuvable.
- **Réparation contextuelle PEV** : lorsqu'une vaccination possède un `facility_id` sentinelle, la formation sanitaire est résolue de manière déterministe via la consultation parente (`encounter_id`).

---

## 5. Alignement Terminologique à 3 Niveaux (`src/terminology/` - Étape 10)

Le service terminologique aligne les libellés cliniques locaux vers **CIM-10**, **SNOMED CT**, **LOINC**, **ATC** et **concepts standards OMOP** (via le cache local DuckDB Athena ou `terminology/sample_vocabularies.parquet` < 1 Mo selon `ADR D-09`) :

| Niveau | Méthode | Condition | Statut de Gouvernance | Comportement Aval (FHIR / OMOP) |
| :--- | :--- | :--- | :--- | :--- |
| **Niveau 1 (`EXACT`)** | `EXACT_CODE` / `EXACT_TERM` | Code officiel ou synonyme exact du catalogue national (`VAL-002`) | `"validé"` | Code standard projeté en FHIR et `standard_concept_id` OMOP. |
| **Niveau 2 (`APPROXIMATE`)** | `APPROXIMATE_RAPIDFUZZ` | Similarité lexicale `>= 85.0 %` | `"à revoir"` *(forcé par validateur Pydantic)* | Candidat documenté pour arbitrage humain ; jamais promu silencieusement comme `"validé"`. |
| **Niveau 3 (`MANUAL_REVIEW`)** | Sous seuil `< 85.0 %` ou inconnu | Score insuffisant (`VAL-010`) | `"à revoir"` | `target_code = None`, `standard_concept_id = 0` en OMOP avec conservation intégrale du libellé source (`*_source_value`). |

Ressources publiées : **5 `ConceptMap`** (`terminology/conceptmaps/*.json`) et **7 `ValueSet` `fr-TG`** (`terminology/valuesets/*.json`).

---

## 6. Mapping Canonique vers HL7 FHIR R4 Togo (`config/fhir_mapping_rules.yaml` - Étapes 11 à 13)

Espace de noms canonique : `http://interop-sante.gouv.tg/fhir`. Tous les identifiants logiques FHIR sont calculés par `deterministic_fhir_id(resource_type, business_key)` (UUID v5) et assemblés en Bundles transactionnels idempotents (`HTTP PUT`) suivant l'ordre topologique strict des dépendances.

| Entité Canonique | Ressource FHIR R4 | Profil National Togo (`ig/`) | Règles Clés de Mapping |
| :--- | :--- | :--- | :--- |
| Hiérarchie MSHP / Districts | `Organization` | `togo-organization` | Tutelle nationale, 6 directions régionales et 44 districts sanitaires. |
| `CanonicalFacility` | `Location` | `togo-location` | 185 FOSA (`CHU`, `CHR`, `HD`, `CMS`, `USP`), coordonnées GPS et rattachement `managingOrganization`. |
| `CanonicalPatient` | `Patient` | `togo-patient` | Identifiant maître `http://interop-sante.gouv.tg/fhir/sid/mpi`, extension `togo-ext-age-precision` (`EXACT`, `YEAR_ONLY`, `ESTIMATED`), région/district de résidence. |
| `CanonicalEncounter` | `Encounter` | `togo-encounter` | Classes `AMB` (ambulatoire), `IMP` (hospitalisation), `EMER` (urgence), période ISO et références `Patient` / `Location`. |
| `CanonicalCondition` | `Condition` | `togo-condition` | Double codage CIM-10 + SNOMED CT lorsqu'aligné, extension `togo-ext-pathology-group` (`MALARIA`, `ARI`, `DIARRHEA`, `HIV`, `TB`, `HTA`, `DIABETES`, `SMI`, `MALNUTRITION`). |
| `CanonicalObservation` | `Observation` | `togo-observation` | Codage LOINC + unités UCUM (`valueQuantity`) ou codage qualitatif HL7 `v2-0078` (`POS`/`NEG`) & SNOMED (`260373001`/`260415000` pour GeneXpert TB). Regroupement automatique systolique (`8480-6`) + diastolique (`8462-4`) en panel LOINC **`85354-9`** par `(mpi_id, encounter_id)`. |
| Actes obstétricaux / `CanonicalPregnancy` | `Procedure` | `togo-procedure` | Césariennes et actes SMI codés SNOMED CT / CIM-10 (`O80`, `O82`, `Z34`), protégés par l'invariant `INV-02` (sujet féminin obligatoire). |
| `CanonicalMedication` | `MedicationRequest` | `togo-medication-request` | Codage OMS ATC (`medicationCodeableConcept`), `intent = "order"`, posologie et durée en jours. |
| `CanonicalImmunization` | `Immunization` | `togo-immunization` | Vaccins PEV Togo (`BCG`, `VPO`, `PENTA`, `RR`, `VAA`), numéro de dose (`protocolApplied.doseNumberPositiveInt >= 1`, invariant `inv-imm-dose`). |
| `CanonicalAggregateIndicator` | `MeasureReport` | FHIR R4 `MeasureReport` (`summary`) | Séries mensuelles agrégées par district sanitaire (`separate_measure_reports: true`), **strictement sans référence `Patient`** (`INV-04`), ré-exportables vers DHIS2 (`dataValueSets` JSON et ADX XML). |

Chaque ressource conserve ses 4 marqueurs de traçabilité dans `meta.tag` (`http://interop-sante.gouv.tg/fhir/cs/traceability`).

---

## 7. ETL HL7 FHIR R4 vers OMOP CDM 5.4 (`config/omop_mapping_rules.yaml` - Étapes 15 & 16)

Le schéma relationnel OMOP CDM 5.4 (`cdm54` + `vocab`) est matérialisé en Parquet analytique (`data/gold/omop/`) et chargeable dans PostgreSQL 15 (`omop_cdm`).

| Ressource FHIR R4 | Table OMOP CDM 5.4 | Règles de Transformation & Concepts Standards |
| :--- | :--- | :--- |
| `Location` / `Organization` | `LOCATION` & `CARE_SITE` | `country_concept_id = 4075697` (Togo) ; `place_of_service_concept_id` : `8717` (`CHU`/`CHR`/Hôpital) ou `8756` (`CMS`/`USP`). |
| `Patient` | `PERSON` & `OBSERVATION_PERIOD` | `gender_concept_id` : `8507` (`male`), `8532` (`female`). `OBSERVATION_PERIOD` calculée sur l'enveloppe `[min, max]` de **toutes** les tables d'événements cliniques du patient (`32817`), éliminant tout événement hors période (`DQD-PLAU-004 = 0`). |
| `Encounter` | `VISIT_OCCURRENCE` | `visit_concept_id` : `9202` (`AMB`), `9201` (`IMP`), `9203` (`EMER`) ; `visit_type_concept_id = 32827`. |
| `Condition` | `CONDITION_OCCURRENCE` | Projection du code CIM-10 vers SNOMED CT standard via la relation Athena `'Maps to'` ; code CIM-10 original préservé dans `condition_source_value`. |
| `Observation` (numérique / labo) | `MEASUREMENT` | Décomposition du panel PA `85354-9` en mesures atomiques `8480-6` et `8462-4` ; mapping UCUM (`Cel -> 586323`, `mm[Hg] -> 8876`, `g/L -> 8636`, `mmol/L -> 8753`, `kg -> 9529`, `cm -> 8582`) ; résultats qualitatifs (`POS -> 9191`, `NEG -> 9189`). |
| `Observation` (contexte social / autre) | `OBSERVATION` | Observations non biologiques rattachées à la visite avec `observation_type_concept_id = 32827`. |
| `MedicationRequest` | `DRUG_EXPOSURE` | Mapping ATC -> concept médicament standard (`RxNorm` / `ATC` standardisé), quantité et `days_supply`. |
| `Immunization` (PEV Togo) | `DRUG_EXPOSURE` | Mapping PEV -> ATC (`BCG -> J07AN01`, `VPO -> J07BF02`, `PENTA -> J07CA09`, `RR -> J07BD53`, `VAA -> J07BL01`) avec `drug_type_concept_id = 32827` (*EHR encounter record*). |
| `Procedure` | `PROCEDURE_OCCURRENCE` | Mapping SNOMED CT de l'acte obstétrical/chirurgical (`procedure_type_concept_id = 32827`). |
| `MeasureReport` (DHIS2) | **EXCLU (`INV-04`)** | **Étanchéité épidémiologique stricte** : aucun agrégat DHIS2 n'entre dans les tables cliniques OMOP ; routage exclusif vers `data/gold/omop/gold_dhis2_indicators.parquet`. |

Tout terme non aligné reçoit honnêtement `*_concept_id = 0` tout en conservant `*_source_value` ; le taux de `concept_id = 0` par domaine est audité par `pipeline omop dqd` (plafond bloquant `<= 5,0 %`, mesuré à **`0,00 %`** sur les concepts cliniques de la cohorte nominale).

---

## 8. Pseudonymisation, Généralisation et Contrats IA (`config/ai_export_rules.yaml` - Étape 17)

Les exports `data/gold/ai/parquet/*.parquet` (prioritaires) et `data/gold/ai/csv/*.csv` (miroirs dénormalisés) appliquent les garde-fous `VAL-005` :

1. **Pseudonymisation cryptographique par domaine** : `HMAC-SHA256(PSEUDONYMIZATION_SALT, f"{domain}:{raw_id}")[:32]` (domaines séparés pour `person` et `visit`, empêchant toute jointure croisée accidentelle). En `ENVIRONMENT=production`, l'utilisation du sel de développement est bloquée.
2. **Généralisation des quasi-identifiants** :
   - Année/date de naissance -> **6 tranches d'âge** (`0-4`, `5-14`, `15-24`, `25-49`, `50-64`, `65+`).
   - Dates cliniques exactes -> **trimestre calendaire** (`AAAA-Q1` à `AAAA-Q4`).
   - Localisation -> **code région sanitaire uniquement** (`TG-LOM`, `TG-MAR`, `TG-PLA`, `TG-CEN`, `TG-KAR`, `TG-SAV`) et **niveau pyramidal** (`CHU`, `CHR`, `CMS`, `USP`) ; suppression des districts, villes, coordonnées GPS et noms d'établissements.
3. **Contrôle anti-fuite et séparation Features / Targets** :
   - Liste noire stricte de **40 colonnes interdites** (`person_id`, `mpi_id`, `birth_date`, `phone_number`, `care_site_name`, dates exactes...) et **6 motifs regex interdits** (`TG-MPI-*`, `TG-FAC-*`, codes districts, dates ISO `AAAA-MM-JJ`, téléphones `+228`, courriels).
   - Séparation physique entre tables explicatives (`visit_features`, `patient_features`) et tables cibles (`visit_targets`, `patient_targets`), validées à 100 % par **10 contrats Pandera `strict=True`**.
