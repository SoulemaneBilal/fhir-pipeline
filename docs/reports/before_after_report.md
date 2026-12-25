# Rapport Consolidé Avant / Après : Pipeline d'Interopérabilité Santé Togo (Étape 18)

> **Date de génération** : `2026-12-25T13:11:56Z`  
> **Amorçage depuis dépôt propre** : `NON (couches Medallion existantes auditées)`  
> **Commande unique de régénération** : `uv run pipeline report before-after --from-clean`

---

## Synthèse Exécutive de Bout en Bout

```mermaid
flowchart LR
    TRUTH["Vérité Terrain<br/>7011 cliniques<br/>+ 5280 DHIS2"] --> DEG["Sources Dégradées (15 %)<br/>Score Bronze : 99.21%<br/>1051 altérations injectées"]
    DEG --> SILV["Couche Silver Nettoyée<br/>Score Silver : 99.45% (+0.24 pts)<br/>3363 cellules réparées"]
    SILV --> MPI["MPI Splink<br/>1015 -> 1000 patients<br/>F1 : 100.00%"]
    MPI --> FHIR["HL7 FHIR R4 Togo<br/>7830 ressources (100.00%)<br/>Récupération : 99.40%"]
    FHIR --> OMOP["OMOP CDM 5.4<br/>DQD Ajusté : 100.00%<br/>0 orphelin FK / 0.00% concept 0"]
    OMOP --> AI["Exports IA Parquet/CSV<br/>Pandera : 10/10 PASS<br/>0 fuite ID direct"]
```

| Indicateur Clé du Pipeline | Avant (Bronze / Dégradé) | Après (Silver / Gold) | Gain / Statut |
| :--- | ---: | ---: | :--- |
| **Score global qualité 6 dimensions** | 99.21% | **99.45%** | **+0.24 pts** (669 anomalies résolues) |
| **Détection des altérations connues** | 1051 injectées | **1050 détectées** | **Rappel 99.90%** |
| **Dédoublonnage patients (MPI Splink)** | 1015 dossiers | **1000 patients maîtres** | **F1 = 100.00%** (Précision 100.00%, Rappel 100.00%) |
| **Récupération clinique vs Vérité Terrain** | 7011 attendus | **6969 récupérés** | **99.40%** (100.00% réconciliés) |
| **Récupération agrégats DHIS2 (`INV-04`)** | 5280 valeurs | **5280 isolées** | **100.00%** (0 fuite clinique) |
| **Mapping terminologique standardisé** | 55 termes locaux | **90.91% mappés** | **0.00%** de `concept_id = 0` en OMOP |
| **Qualité finale FHIR R4 / OMOP DQD / IA** | Sources hétérogènes | **FHIR 100.00% / DQD 100.00%** | **Pandera 10/10 PASS**, **0 fuite ID** |

---

## 1. Comparaison Qualité Initiale vs Finale (6 Dimensions & Conformité Gold)

### 1.1 Évolution sur les 6 Dimensions Normatives (DAMA / ISO 25012)

| Dimension | Avant (Bronze) | Après (Silver) | Évolution |
| :--- | ---: | ---: | ---: |
| **Complétude** (`completeness`) | 96.67% | **96.69%** | +0.02 pts |
| **Exactitude** (`accuracy`) | 99.59% | **100.00%** | +0.41 pts |
| **Cohérence** (`consistency`) | 99.88% | **100.00%** | +0.12 pts |
| **Unicité** (`uniqueness`) | 99.97% | **100.00%** | +0.03 pts |
| **Validité** (`validity`) | 99.17% | **100.00%** | +0.83 pts |
| **Actualité** (`timeliness`) | 99.98% | **100.00%** | +0.02 pts |
| **SCORE GLOBAL** | **99.21%** | **99.45%** | **+0.24 pts** |

### 1.2 Impact du Moteur de Nettoyage Déclaratif Silver (**3363** modifications tracées)

| Règle appliquée | Cellules réparées | Tables concernées |
| :--- | ---: | :--- |
| `RULE-DATE-001` | 2841 | `conditions`, `encounters`, `immunizations`, `patients`, `prescriptions` |
| `RULE-CLIN-001` | 166 | `conditions`, `encounters` |
| `RULE-MEAS-001` | 106 | `observations` |
| `RULE-MEAS-002` | 99 | `observations` |
| `RULE-FACI-001` | 59 | `encounters` |
| `RULE-DATE-002` | 21 | `patients` |
| `RULE-NAME-002` | 20 | `patients` |
| `RULE-SENT-001` | 20 | `patients` |
| `RULE-NAME-001` | 18 | `patients` |
| `RULE-ENCO-001` | 13 | `patients` |

### 1.3 Conformité des Couches Gold (FHIR R4, OMOP CDM 5.4, Exports IA)

- **HL7 FHIR R4 (Profils nationaux Togo)** : **7830** ressources validées en couche finale (`100.00%`, 0 erreur structurelle).
- **OMOP CDM 5.4 (Data Quality Dashboard - Cadre de Kahn)** : **31/37 PASS** (83.78% brut), **6 exceptions contextuelles justifiées**, **0 échec bloquant** -> **100.00% ajusté**, **0 orphelin** sur 16 clés étrangères.
- **Exports Analytiques IA (Parquet + miroir CSV)** : **10/10** tables validées par contrats **Pandera (`strict=True`)**, **0 fuite d'identifiant direct**.

---

## 2. Taux de Récupération face à la Vérité Terrain (`data/truth/`)

| Domaine Clinique | Vérité Terrain | Récupérés en Couche Finale | Quarantaine Amont | Rejets Validation FHIR | Taux de Récupération | Taux Réconcilié |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Patient** | 1000 | 1000 | 0 | 0 | **100.00%** | 100.00% |
| **Encounter** | 1302 | 1302 | 0 | 0 | **100.00%** | 100.00% |
| **Condition** | 1302 | 1302 | 0 | 0 | **100.00%** | 100.00% |
| **Observation** | 1800 | 1758 | 42 | 0 | **97.67%** | 100.00% |
| **MedicationRequest** | 1302 | 1302 | 0 | 0 | **100.00%** | 100.00% |
| **Immunization** | 305 | 305 | 0 | 0 | **100.00%** | 100.00% |
| **TOTAL CLINIQUE** | **7011** | **6969** | **42** | **0** | **99.40%** | **100.00%** |
| **Agrégats DHIS2 (`MeasureReport`, `INV-04`)** | **5280** | **5280** | **0** | **0** | **100.00%** | **100.00%** |

---

## 3. Registre Consolidé des Rejets et Quarantaines par Cause

- **Total des enregistrements isolés en quarantaine (toutes couches)** : **42** (0 perte silencieuse, 0 blocage de lot).
- **Répartition par couche** : `raw_ingestion` = **0**, `silver_cleaning` = **0**, `canonical_model` = **42**, `fhir_transform` = **0**, `fhir_validation` = **0**.

| Couche | Entité | Code Erreur | Cause Racine Expliquée | Effectif | Part (%) |
| :--- | :--- | :--- | :--- | ---: | ---: |
| `canonical_model` | `observation` | `VAL_ERR_PYDANTIC` | Observation dépourvue de valeur numérique et textuelle (sentinelle nettoyée en NaN) | **42** | 100.00% |

---

## 4. Performance du Mapping Terminologique et Couverture OMOP

- **Catalogue évalué** : **55** termes locaux distincts représentant **4801** occurrences cliniques (seuil RapidFuzz = `85.0%`).
- **Taux global d'alignement** : **90.91%** (dont **81.82%** de correspondances exactes, 0 promotion automatique sous le seuil).
- **Taux global de `concept_id = 0` dans OMOP CDM 5.4** : **0.00%**.

| Domaine | Termes | Occurrences | Exact | Approché (RapidFuzz) | Revue Manuelle | Taux Exact | Taux Mappé | Lignes OMOP | % Concept 0 OMOP |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Condition** | 25 | 1360 | 19 | 3 | 3 | 76.00% | **88.00%** | 1302 | **0.00%** |
| **Drug** | 17 | 1625 | 15 | 1 | 1 | 88.24% | **94.12%** | 1607 | **0.00%** |
| **Measurement** | 13 | 1816 | 11 | 1 | 1 | 84.62% | **92.31%** | 1758 | **0.00%** |

---

## 5. Performance du Rapprochement de Patients (Master Patient Index - Splink)

- **Consolidation d'identités** : **1015** dossiers patients Silver consolidés en **1000** patients maîtres uniques (**15** doublons inter-établissements fusionnés).
- **Seuils décisionnels (`VAL-004`)** : fusion automatique `P >= 0.95`, revue humaine `0.70 <= P < 0.95`.

| Métrique d'Évaluation Splink (face à `RULE-DUPL-001`) | Valeur Mesurée |
| :--- | ---: |
| Paires de doublons réelles injectées (Vérité Terrain) | **15** |
| Paires prédites au-dessus du seuil (`P >= 0.95`) | **15** |
| Vrais Positifs (`TP`) | **15** |
| Faux Positifs (`FP` - fusions indues) | **0** |
| Faux Négatifs (`FN` - doublons manqués) | **0** |
| Vrais Négatifs (`TN`) | **514590** |
| **Précision (`TP / (TP + FP)`)** | **100.00%** |
| **Rappel (`TP / (TP + FN)`)** | **100.00%** |
| **Score F1** | **100.00%** |

---

*Rapport généré automatiquement par `src.reporting` (Étape 18) - 100 % des indicateurs sont calculés dynamiquement à partir des artefacts du pipeline.*
