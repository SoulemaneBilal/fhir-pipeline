# Rapport d'Alignement Terminologique et ConceptMaps FHIR R4 (Étape 10)

- **Date de génération** : `2026-11-08T00:00:00Z`
- **Seuil de similarité RapidFuzz appliqué** : `85.0%`
- **Termes cliniques distincts analysés** : `55`
- **Occurrences totales dans le Lakehouse** : `4,801`
- **Taux global de mapping (Exact + Approché)** : **`90.91%`**
- **Taux global d'alignement Exact (Niveau 1 validé)** : **`81.82%`**

## 1. Synthèse des Taux de Mapping par Domaine OMOP

| Domaine OMOP | Termes | Occurrences | Niveau 1 (Exact) | Niveau 2 (RapidFuzz) | Niveau 3 (Revue) | Taux Mappé (%) | Validés | À revoir |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Condition** | 25 | 1,360 | 19 (76.0%) | 3 | 3 | **88.0%** | 19 | 6 |
| **Drug** | 17 | 1,625 | 15 (88.2%) | 1 | 1 | **94.1%** | 15 | 2 |
| **Measurement** | 13 | 1,816 | 11 (84.6%) | 1 | 1 | **92.3%** | 11 | 2 |

## 2. Échantillon Audité de Correspondances Terminologiques (20 Enregistrements)

| Domaine | Pathologie | Code Source | Libellé Source | Vocab Cible | Code Cible | Libellé Standard (FR) | OMOP ID | Niveau | Score (%) | Statut |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- | ---: | :--- |
| Condition | TB | `A15.0` | Tuberculose du poumon, confirmée par examen microscopique de l'expectoration | ICD10 | `A15.0` | Tuberculose pulmonaire confirmée par microscopie | 4134114 | `EXACT` | 100.0% | **validé** |
| Condition | SMI | `Z34.0` | Surveillance d'une première grossesse normale (CPN) | ICD10 | `Z34.0` | Surveillance de première grossesse normale (CPN) | 4181467 | `EXACT` | 100.0% | **validé** |
| Condition | SMI | `O80` | Accouchement spontané par voie basse | ICD10 | `O80` | Accouchement unique spontané | 45572212 | `EXACT` | 100.0% | **validé** |
| Condition | HTA | `I10` | Hypertension essentielle (primitive) | ICD10 | `I10` | Hypertension artérielle essentielle | 45576870 | `EXACT` | 100.0% | **validé** |
| Condition | Malaria | `-` | Paludisme a Plasmodium falciparumm | ICD10 | `B50.9` | Paludisme à Plasmodium falciparum | 4158563 | `APPROXIMATE` | 98.5% | **à revoir** |
| Condition | Malaria | `B50.0` | Paludisme | ICD10 | `B50.0` | Paludisme grave avec complications cérébrales | 4158560 | `EXACT` | 100.0% | **validé** |
| Condition | HTA | `I10` | Hypertension artérielle | ICD10 | `I10` | Hypertension artérielle essentielle | 45576870 | `EXACT` | 100.0% | **validé** |
| Condition | Diabetes | `-` | Diabete sucre de type 2 sans complications | ICD10 | `E11.9` | Diabète de type 2 sans complication | 45543169 | `APPROXIMATE` | 90.9% | **à revoir** |
| Condition | - | `LOCAL-999` | Syndrome mystérieux idiopathique X99 | - | `-` | - | 0 | `MANUAL_REVIEW` | 45.0% | **à revoir** |
| Condition | Diarrhea | `A09.0` | Autre gastro-entérite et colite infectieuse | ICD10 | `A09.0` | Gastro-entérite d'origine infectieuse | 45548694 | `EXACT` | 100.0% | **validé** |
| Condition | Diabetes | `E11.9` | Diabète de type 2 sans complication | ICD10 | `E11.9` | Diabète de type 2 sans complication | 45543169 | `EXACT` | 100.0% | **validé** |
| Condition | - | `-` | Douleur atypique non classée | - | `-` | - | 0 | `MANUAL_REVIEW` | 46.4% | **à revoir** |
| Condition | Diarrhea | `A09.0` | Gastro-entérite aiguë | ICD10 | `A09.0` | Gastro-entérite d'origine infectieuse | 45548694 | `EXACT` | 100.0% | **validé** |
| Condition | - | `-` | Affection cosmique indéterminée ZZZ | - | `-` | - | 0 | `MANUAL_REVIEW` | 61.6% | **à revoir** |
| Condition | ARI | `J18.9` | Infection respiratoire aiguë | ICD10 | `J18.9` | Pneumopathie aiguë sans précision | 4124847 | `EXACT` | 100.0% | **validé** |
| Condition | Malaria | `B50.9` | Paludisme à Plasmodium falciparum, sans précision | ICD10 | `B50.9` | Paludisme à Plasmodium falciparum | 4158563 | `EXACT` | 100.0% | **validé** |
| Condition | Malnutrition | `-` | Malnutrition protéino-énergétique grave | ICD10 | `E43` | Malnutrition protéino-énergétique sévère (MAS) | 45543187 | `EXACT` | 100.0% | **validé** |
| Condition | ARI | `-` | Pneumopathie aigue sans precision patient | ICD10 | `J18.9` | Pneumopathie aiguë sans précision | 4124847 | `APPROXIMATE` | 95.0% | **à revoir** |
| Condition | ARI | `J18.9` | Pneumopathie, sans précision | ICD10 | `J18.9` | Pneumopathie aiguë sans précision | 4124847 | `EXACT` | 100.0% | **validé** |
| Condition | Malnutrition | `E44.0` | Malnutrition protéino-énergétique modérée | ICD10 | `E44.0` | Malnutrition protéino-énergétique modérée (MAM) | 45543188 | `EXACT` | 100.0% | **validé** |

## 3. Cas Orientés vers la Revue Humaine (`status = 'à revoir'` VAL-010)

| Domaine | Libellé Source | Niveau | Score (%) | Code Cible Retenu | Meilleur Candidat Indicatif | Motif de Revue |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| Condition | Syndrome mystérieux idiopathique X99 | `MANUAL_REVIEW` | 45.0% | `None` | `62315008` (Diarrhée) | Score RapidFuzz (45.0%) inférieur au seuil (85.0%) aucune promotion automatique autorisée |
| Condition | Douleur atypique non classée | `MANUAL_REVIEW` | 46.4% | `None` | `O80` (Accouchement unique spontané) | Score RapidFuzz (46.4%) inférieur au seuil (85.0%) aucune promotion automatique autorisée |
| Condition | Affection cosmique indéterminée ZZZ | `MANUAL_REVIEW` | 61.6% | `None` | `86406008` (Infection à VIH) | Score RapidFuzz (61.6%) inférieur au seuil (85.0%) aucune promotion automatique autorisée |
| Drug | Élixir alchimique expérimental 404 | `MANUAL_REVIEW` | 48.9% | `None` | `C09AA02` (Énalapril) | Score RapidFuzz (48.9%) inférieur au seuil (85.0%) aucune promotion automatique autorisée |
| Measurement | Dosage quantique subatomique inconnu | `MANUAL_REVIEW` | 47.8% | `None` | `25836-8` (Charge virale plasmatique VIH-1) | Score RapidFuzz (47.8%) inférieur au seuil (85.0%) aucune promotion automatique autorisée |
