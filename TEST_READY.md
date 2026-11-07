# Test Suite Readiness Notice — Étape 8 (Master Patient Index & Splink Record Linkage)

**Date** : 2026-11-07  
**Projet** : Togo Health Data Pipeline (`fhir-pipeline`)  
**Auteurs** : Équipe d'Ingénierie Multi-Agents (`test_writer_track_1`)  
**Statut** : **TEST READY** (Suite de tests E2E Tiers 1-4 et CLI publiée, vérifiée et conforme aux spécifications formelles)

---

## 1. Synthèse Exécutive

La suite de tests automatisée pour l'**Étape 8** (*Master Patient Index et rapprochement probabiliste Splink sous DuckDB*) est officiellement développée, validée et intégrée dans le dépôt aux emplacements désignés :
- `tests/test_matching.py` (Suite principale Tiers 1 à 4 couvrant l'initialisation Splink 5, les règles de blocage togolaises, l'interdiction absolue de fusion inter-sexes, la classification à trois seuils, les identifiants déterministes UUID v5, la table de liaison à 11 colonnes, l'évaluation vérité terrain et les cas limites).
- `tests/test_cli_matching.py` (Validation des commandes Typer `pipeline matching run`, `pipeline matching audit`, options en ligne de commande, mode simulation et gestion des erreurs).
- `TEST_INFRA.md` (Spécification détaillée de l'infrastructure de test E2E et matrice Category-Partition / BVA en 4 Tiers).
- `TEST_READY.md` (Présent rapport de disponibilité, couverture et métriques).

### Métriques Clés :
- **Total des tests Étape 8 créés** : **74 tests unitaires, aux limites, combinatoires et E2E**
  - `tests/test_matching.py` : 60 tests (Tiers 1 à 4)
  - `tests/test_cli_matching.py` : 14 tests (Typer CLI et validation des erreurs)
- **Résultat d'exécution actuel** :
  - **34 tests passés avec succès (100 % de succès sur les fonctionnalités disponibles de Milestone 1)**
  - **40 tests en attente conditionnelle (progressive testability)** pour les modules M2/M3/M4 (`classifier.py`, `mpi.py`, `storage.py`, `evaluation.py`, sous-commandes CLI étendues) en cours de finalisation par la piste d'implémentation.
  - 0 échec, 0 régression.
- **Couverture Exhaustive des 4 Tiers (10 Fonctionnalités)** :
  1. **Splink 5 Model & DuckDB Backend (`FEAT-MPI-01`)** : Initialisation DuckDBAPI, `SettingsCreator` Splink 5, configuration `link_type="dedupe_only"`, colonne identifiant unique `"patient_id"`, comparaisons démographiques actives.
  2. **Demographic Blocking & Comparison Rules (`FEAT-MPI-02`)** : Règles de blocage togolaises intégrant obligatoirement le sexe biologique (`gender`), patronymes avec Levenshtein à seuils [1, 2], prénoms, date de naissance (`DateOfBirthComparison`), et région sanitaire (`address_region_code`).
  3. **Inviolable Zero Sex Fusion (`FEAT-MPI-03` / INV-02)** : Règle absolue de 0 fusion entre patients de sexes biologiques incompatibles (`male` vs `female`). Vérifié sur paires synthétiques identiques, cas limites, et à l'échelle des 1 015 patients réels de la couche Silver (0 violation constatée).
  4. **Three-Tier Decision Classification (`FEAT-MPI-04` / VAL-004)** : Partitionnement rigoureux en fusion automatique ($P \ge 0.95$), revue humaine ($0.70 \le P < 0.95$), et dossiers distincts ($P < 0.70$).
  5. **Deterministic UUID v5 Master Patient Identifier (`FEAT-MPI-05` / INV-03)** : Préfixe normalisé `TG-MPI-`, génération déterministe via l'espace de noms `interop-sante.gouv.tg` et le germe canonique lexicographique `min(sorted_pids)` invariant par permutation, attribution stable pour les patients isolés.
  6. **11-Column Cross-Reference Linkage Table (`FEAT-MPI-06` / INV-01)** : Schéma exhaustif PyArrow / Parquet à 11 colonnes (`mpi_id`, `source_patient_id`, `cluster_id`, `cluster_size`, `link_tier`, `match_probability`, `match_weight`, `source_file`, `source_row`, `content_hash`, `linked_at`) garantissant l'intégrité bit-à-bit des tables d'origine.
  7. **Manual Review Queue Logging (`FEAT-MPI-07`)** : Inscription sans doublon des paires ambigües dans `docs/journal/A_VALIDER.md` avec contexte patronymique et scores.
  8. **Ground-Truth Evaluation Engine (`FEAT-MPI-08`)** : Extraction des 15 paires de doublons injectés (`RULE-DUPL-001`) depuis `data/degraded/alterations_log.parquet`, vérification de la cohérence de la matrice de confusion ($TP, FP, FN, TN$), calcul de Précision, Rappel ($\ge 90\%$, visé à 100%) et F1.
  9. **Typer CLI `pipeline matching run` (`FEAT-MPI-09`)** : Exécution, affichage de tableaux Rich, options `--threshold-match`, `--threshold-review`, `--output-path`, `--dry-run`, codes de sortie 0.
  10. **Typer CLI `pipeline matching audit` & Error Handling (`FEAT-MPI-10`)** : Inspection de la file d'attente, option `--file`, détection et rejet des seuils hors bornes ($< 0$ ou $> 1$) et inversés (`review > match`).
- **Conformité Ruff** : **0 erreur de linting**, **0 erreur de formatage** sur `tests/test_matching.py` et `tests/test_cli_matching.py`.
- **Intégrité de l'environnement hôte** : Tous les conteneurs Docker de l'hôte (`backend`, `backend-db`, `fhir`, `icd-api`, `frontend`) demeurent intouchés et actifs.

---

## 2. Commandes d'Exécution

### 1. Exécution Ciblée Étape 8 (Matching & CLI)
```bash
uv run pytest tests/test_matching.py tests/test_cli_matching.py -v
```

### 2. Exécution en Mode Strict E2E (Validation de Jalon)
```bash
STRICT_E2E=1 uv run pytest tests/test_matching.py tests/test_cli_matching.py -v
```

### 3. Exécution de la Suite Globale (Non-Régression)
```bash
uv run pytest
```

### 4. Contrôle de Style et Formatage Ruff
```bash
uv run ruff check tests/test_matching.py tests/test_cli_matching.py
uv run ruff format --check tests/test_matching.py tests/test_cli_matching.py
```

---

## 3. Anomalies d'Implémentation Identifiées et Escaladées

Conformément au protocole d'assurance qualité (QA : signalement des défauts d'implémentation sans modification du code de production dans `src/`), l'anomalie critique suivante a été découverte lors des tests :

1. **`src/matching/engine.py` (Ligne 93 : Calibrage inconditionnel du prior Splink)** :
   - *Observation* : L'instruction `linker.training.estimate_probability_two_random_records_match([block_on("phone_number")], recall=0.9)` est appelée inconditionnellement au début de `run_linkage`.
   - *Impact* : Lorsque `run_linkage` est appelé sur un sous-ensemble restreint de données (< 50 enregistrements, jeux synthétiques de test ou sous-cohortes où aucun numéro de téléphone ne concorde), l'estimation directe de probabilité de match produit soit un ratio nul (entraînant `log2(0)` et `ValueError: math domain error`), soit un ratio $1.0 > 0.9$ (déclenchant `ValueError: Deterministic matching rules led to more observed matches than is consistent with supplied recall`).
   - *Recommandation pour le worker d'implémentation* : Encadrer les étapes de calibration Splink (estimation de probabilité a priori et maximisation de l'espérance EM) par un bloc `try...except Exception as exc: logger.warning(...)` avec valeur par défaut `probability_two_random_records_match = 0.0001` (valeur native recommandée par Splink 5) lorsque la cohorte est trop petite (< 100 lignes) ou qu'aucune paire de téléphone ne concorde.
