# Rapport de Couverture de Code et d'Assurance Qualité Automatisée (Étape 20)

- **Projet** : Pipeline de standardisation et d'interopérabilité des données de santé au Togo (`fhir-pipeline`)
- **Outil de mesure** : `pytest 9.2.0` + `pytest-cov 7.1.0` (`coverage.py`, `branch = true`)
- **Périmètre instrumenté** : `src/` (**129 modules Python**, 17 sous-packages + `src/cli.py`)
- **Seuil bloquant CI (`fail_under`)** : **80,00 %** (couverture combinée instructions + branches)
- **Commande de référence** :
  ```bash
  STRICT_E2E=1 uv run pytest --cov=src --cov-report=term-missing --cov-report=xml:coverage.xml
  ```

---

## 1. Synthèse Globale Exécutée

| Indicateur | Valeur mesurée | Statut |
| :--- | :---: | :---: |
| **Tests collectés** | **1 494** | - |
| **Tests réussis (`passed`)** | **1 493** | CONFORME |
| **Tests en échec (`failed`)** | **0** | CONFORME |
| **Tests sautés (`skipped`)** | **1** (`CHECK_HOST_CONTAINERS=1`, garde-fou hôte local) | CONFORME |
| **Modules Python instrumentés (`src/`)** | **129** | - |
| **Instructions exécutables (`statements`)** | **13 909** (`12 475` couvertes / `1 434` non couvertes) | - |
| **Couverture d'instructions (lignes)** | **89,69 %** | CONFORME |
| **Branches conditionnelles (`branches`)** | **4 676** (`3 425` couvertes / `953` partielles) | - |
| **Couverture de branches** | **73,25 %** | CONFORME |
| **Couverture globale combinée (`branch = true`)** | **85,55 %** (seuil CI : `>= 80,00 %`) | **CONFORME (+5,55 pts)** |

---

## 2. Répartition de la Couverture par Sous-Package (`src/`)

Toutes les valeurs ci-dessous proviennent directement de l'export `coverage.json` généré par l'exécution complète de la suite de 1 494 tests sous `STRICT_E2E=1`.

| Package / Module | Fichiers | Instructions (`Stmts`) | Manquantes (`Miss`) | Couverture Lignes | Branches | Couverture Combinée (`branch=true`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `src/__init__.py` | 1 | 1 | 0 | 100,00 % | 0 | **100,00 %** |
| `src/generation` (Étape 3 : Vérité terrain & DHIS2) | 6 | 620 | 13 | 97,90 % | 110 | **96,99 %** |
| `src/profiling` (Étape 6 : Profilage 6D ISO 25012) | 5 | 749 | 34 | 95,46 % | 310 | **92,73 %** |
| `src/export_ai` (Étape 17 : Exports IA & Datasheet) | 6 | 607 | 21 | 96,54 % | 186 | **92,69 %** |
| `src/terminology` (Étapes 2 & 10 : URIs, Athena, 3 niveaux) | 8 | 1 166 | 87 | 92,54 % | 444 | **88,63 %** |
| `src/canonical_model` (Étape 9 : Modèle pivot Pydantic v2) | 14 | 1 400 | 106 | 92,43 % | 492 | **88,37 %** |
| `src/degradation` (Étape 4 : Stress-test 16 règles) | 6 | 547 | 49 | 91,04 % | 168 | **88,11 %** |
| `src/reporting` (Étape 18 : Rapport avant/après & bootstrap) | 5 | 441 | 35 | 92,06 % | 94 | **87,85 %** |
| `src/omop_etl` (Étapes 15 & 16 : OMOP CDM 5.4 & DQD Kahn) | 10 | 1 292 | 117 | 90,94 % | 328 | **87,22 %** |
| `src/fhir_transform` (Étape 12 : Mapping FHIR R4 Togo) | 17 | 1 263 | 119 | 90,58 % | 444 | **85,88 %** |
| `src/security` (Étape 19 : Secrets, accès HAPI, ATNA SHA-256) | 6 | 335 | 38 | 88,66 % | 124 | **85,84 %** |
| `src/matching` (Étape 8 : MPI Splink 5 / DuckDB) | 8 | 356 | 39 | 89,04 % | 102 | **85,59 %** |
| `src/validation` (Étape 13 : Validation FHIR & Quarantaine) | 6 | 606 | 64 | 89,44 % | 196 | **84,79 %** |
| `src/cli.py` (Point d'entrée Typer unifié, 16 groupes) | 1 | 1 305 | 171 | 86,90 % | 374 | **83,38 %** |
| `src/cleaning` (Étape 7 : Nettoyage déclaratif Silver) | 13 | 998 | 124 | 87,58 % | 382 | **83,04 %** |
| `src/loading` (Étape 14 : Chargement HAPI, OpenHIM, DHIS2) | 6 | 718 | 117 | 83,70 % | 210 | **80,50 %** |
| `src/ig` (Étape 11 : Compilation SUSHI & validation profils IG) | 4 | 874 | 118 | 86,50 % | 460 | **79,69 %** |
| `src/ingestion` (Étape 5 : Connecteurs Raw -> Bronze) | 7 | 631 | 182 | 71,16 % | 252 | **65,01 %** |
| **TOTAL `src/`** | **129** | **13 909** | **1 434** | **89,69 %** | **4 676** | **85,55 %** |

> **Analyse des branches non couvertes résiduelles** : les lignes non exécutées se concentrent principalement sur les adaptateurs réseau/sous-processus externes nécessitant des démons tiers en direct (appels HTTP live vers HAPI FHIR/OpenHIM non simulés dans `src/loading/`, exécution Java externe `validator_cli.jar` dans `src/validation/hl7_runner.py`, et branches défensives d'encodages Excel corrompus rares dans `src/ingestion/`). L'ensemble de la logique métier pure dépasse 88 % à 97 % de couverture.

---

## 3. Taxonomie de la Suite de Tests Automatisés (Étape 20)

Conformément aux exigences de l'Étape 20 de `technique.md`, la stratégie d'assurance qualité repose sur quatre niveaux complémentaires :

1. **Tests unitaires par règle métier (`tests/test_rules_and_properties.py` - Partie 1, ainsi que les suites dédiées par étape)** :
   - Couverture paramétrée explicite des 10 règles déclaratives du catalogue Silver (`RULE-DATE-001`, `RULE-DATE-002` convention `VAL-003`, `RULE-NAME-001`, `RULE-NAME-002`, `RULE-ENCO-001`, `RULE-MEAS-001` & `RULE-MEAS-002` sécurité tension artérielle/glycémie `VAL-007`, `RULE-CLIN-001`, `RULE-FACI-001` seuil `VAL-009`, `RULE-SENT-001`).
   - Vérification unitaire de l'invariant biologique `INV-02` (rejet d'acte obstétrical sur patient masculin par `ResourceValidator`) et des règles de généralisation de confidentialité IA (`VAL-005`).
2. **Tests de propriétés algébriques (`tests/test_rules_and_properties.py` - Partie 2)** :
   - **Déterminisme par graine (`P1`)** : égalité stricte `DataFrame` sur les générations et dégradations répétées pour `seed in {7, 42, 2026}`, divergence vérifiée entre graines distinctes, déterminisme UUID v5 & HMAC-SHA256 avec séparation stricte des domaines.
   - **Idempotence (`P2`)** : `T(T(x)) == T(x)` vérifié sur les fonctions pures de nettoyage, le masquage PII des URLs d'audit et un double passage complet de `CleaningEngine.clean_directory()` (second passage produisant `0` modification et des tables Parquet identiques).
   - **Conservation sans perte silencieuse (`P3`)** : pour chacune des 6 entités cliniques traversant le modèle canonique, `acceptés + quarantaine == entrée Silver`.
3. **Test de bout en bout complet sur 100 patients synthétiques (`tests/test_e2e_100_patients.py`)** :
   - Exécution intégrale dans un espace temporaire vierge (`tmp_path`) de toute la chaîne Medallion sur `N = 100` patients (`seed = 42`) : Vérité terrain + DHIS2 -> Dégradation 16 règles -> Raw/Bronze -> Profilage Bronze -> Nettoyage Silver -> Profilage Silver -> MPI Splink (`> 100` entrées dédupliquées vers `100` patients maîtres) -> Modèle Canonique -> Terminologie 3 niveaux -> Bundles FHIR R4 Togo -> Validation FHIR (`100 %` conformes) -> Export DHIS2 JSON/ADX (`INV-04`, `5 280` valeurs agrégées, `0` fuite patient) -> ETL OMOP CDM 5.4 (`100` personnes, `0` orphelin FK) -> DQD Kahn (`0` échec bloquant, `100,00 %` ajusté) -> Exports IA Pandera (`10/10` tables, `0` fuite nominative, idempotence SHA-256) -> Rapport Avant/Après -> Scan de secrets (`0` alerte).
4. **Intégration Continue complète GitHub Actions (`.github/workflows/ci.yml`)** :
   - **Job 1 (`lint-and-security`)** : lint Ruff, vérification de formatage Ruff, validation statique `docker compose config`, double scan de secrets (`pipeline security scan-secrets --strict` + Gitleaks v8.24.2) et garde-fou d'environnement de production (`pipeline security check-env --env production`).
   - **Job 2 (`ig-build-and-validate`)** : compilation conteneurisée SUSHI (`pipeline ig build --docker` -> 37 artefacts FHIR R4, 0 erreur), validation structurelle des 9 profils nationaux (`pipeline ig validate`) et publication statique du guide (`pipeline ig publish`).
   - **Job 3 (`e2e-and-coverage`)** : exécution explicite du pipeline de bout en bout sur **100 patients synthétiques** (`pipeline report before-after --from-clean --patients 100 --seed 42` + exports DHIS2 + tests E2E 100 patients & propriétés), amorçage de la cohorte nominale et exécution de la suite complète Pytest avec mesure de couverture bloquante (`--cov=src`, `fail_under = 80.0`) et publication des artefacts CI (`coverage.xml`, rapports qualité).
