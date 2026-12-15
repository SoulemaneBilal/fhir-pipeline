# Rapport de Validation Officielle FHIR R4 et Quarantaine (Étape 13)

## 1. Synthèse de la Validation

- **Moteur exécuté** : `togo_ig_local`
- **Bundles analysés** : `158`
- **Ressources analysées** : `7830`
- **Ressources validées (couche finale 0 erreur)** : `7830`
- **Ressources isolées en quarantaine** : `0`
- **Messages classés** : `0` erreur(s), `0` avertissement(s), `158` information(s)
- **Bundles écrits en couche finale** : `158`

## 2. Taux de Récupération contre la Vérité Terrain (`data/truth/`)

| Domaine Clinique | Vérité Terrain | FHIR Validées | Équiv. Mesures | Quarantaine Amont | Rejets Validation | Taux Récupération | Taux Expliqué |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Patient** | 1000 | 1000 | 1000 | 0 | 0 | **100.00%** | **100.00%** |
| **Encounter** | 1302 | 1302 | 1302 | 0 | 0 | **100.00%** | **100.00%** |
| **Condition** | 1302 | 1302 | 1302 | 0 | 0 | **100.00%** | **100.00%** |
| **Observation** | 1800 | 1658 | 1758 | 42 | 0 | **97.67%** | **100.00%** |
| **MedicationRequest** | 1302 | 1302 | 1302 | 0 | 0 | **100.00%** | **100.00%** |
| **Immunization** | 305 | 305 | 305 | 0 | 0 | **100.00%** | **100.00%** |

- **Taux global de récupération clinique** : **99.40%**
- **Taux global comptabilisé (validées + quarantaines expliquées)** : **100.00%**
- **Agrégats DHIS2 (`MeasureReport`)** : `5280` / `5280` (**100.00%**)

## 3. Registre des Rejets de Validation

Aucun rejet de validation détecté : **0 ressource en erreur**.
