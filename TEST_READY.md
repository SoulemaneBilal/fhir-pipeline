# Test Suite Readiness Notice — Étape 9: Pivot vers le Modèle Canonique

**Date** : 2026-11-07  
**Projet** : Togo Health Data Pipeline (`fhir-pipeline`)  
**Auteur** : `e2e_test_writer_1` (E2E Testing Track Lead)  
**Statut** : **TEST READY** (Suite de tests E2E Tiers 1-4 et CLI publiée, vérifiée et conforme aux spécifications formelles)

---

## 1. Synthèse Exécutive

La suite complète de tests de validation opaque-box pour l'**Étape 9** (*Pivot vers le Modèle Canonique*) a été conçue, implémentée, formellement vérifiée par les linters et intégrée au dépôt.

### Fichiers de Tests Créés :
1. `tests/test_canonical_models.py` (100 tests) : Schémas Pydantic v2 stricts des 9 entités cliniques et administratives togolaises, modèle de traçabilité de base `CanonicalBaseModel`, alias français bilingues, et cas limites.
2. `tests/test_canonical_quarantine.py` (20 tests) : Schéma `QuarantineRecord`, moteur `QuarantineManager`, taxonomie standardisée des codes d'erreur `VAL_ERR_*`, stockage Parquet et non-blocage.
3. `tests/test_canonical_transformers.py` (22 tests) : Mappers Silver-to-Canonical (patients + MPI, FOSA géographie, consultations, actes cliniques, réparation déterministe des sentinelles vaccinales, corrélation SMI de grossesse et veto `INV-02`).
4. `tests/test_canonical_pipeline.py` (8 tests) : Orchestrateur de transformation par lots, persistance du Lakehouse dans `data/canonical/`, validation stricte à 100% par Pydantic v2 et scénarios réels sur données Silver.
5. `tests/test_cli_canonical.py` (14 tests) : Commandes Typer `pipeline canonical transform` et `pipeline canonical validate`, options `--entity`, `--dry-run`, répertoires configurables et aides en français.
6. `TEST_INFRA.md` : Spécification détaillée de l'infrastructure de test en 4 Tiers.

### Métriques Clés (Validation Finale Gate M5) :
- **Total des tests Étape 9 (Tiers 1 à 4 E2E)** : **164 / 164 tests passés** en mode `STRICT_E2E=1` (0 skip, 0 échec).
- **Total avec suites adversariales & empiriques (Tier 5)** : **468 / 468 tests passés** (`test_canonical_*.py`, `test_cli_canonical.py`, `test_adversarial_canonical_*.py`, `test_challenger_m*_empirical.py`).
- **Suite Globale de Non-Régression (Étapes 0 à 9)** :
  - **975 / 975 tests globaux passés à 100%** (0 régression sur les étapes 0 à 8).
- **Conformité Qualité & Ruff** :
  - **0 erreur de linting** (`uv run ruff check .`).
  - **0 erreur de formatage** (`uv run ruff format --check .` sur 117 fichiers).
- **Protection de l'Hôte** : Aucun conteneur Docker n'a été altéré ou relancé.

---

## 2. Inventaire Détaillé des Tiers de Test

### Tier 1 : Couverture Fonctionnelle ($\ge 5$ cas par composant)
- **BaseModel & Traçabilité** : 5 tests validant l'instanciation, la conservation de `source_file`, `source_row`, `content_hash` SHA-256, les horodatages ISO UTC et la version du pipeline.
- **Les 9 Entités Canoniques** : 5 tests nominaux par entité (Patient avec/sans téléphone et âge estimé, Facility avec les 4 niveaux pyramidaux, Encounter ambulatoire/hospitalier, Condition sur les 9 pathologies prioritaires, Observation quantitative et qualitative, Medication avec codes ATC et posologie, Immunization avec les 9 vaccins PEV, Pregnancy avec CPN et accouchement, AggregateIndicator DHIS2).
- **Alias Français Bilingues** : Vérification biunivoque des classes alias (`Patient`, `Structure`, `Consultation`, `Diagnostic`, `Examen`/`Observation`, `Médicament`/`Medicament`, `Vaccination`, `Grossesse`, `IndicateurAgrege`).
- **Moteur de Quarantaine** : 5 tests validant l'instanciation de `QuarantineRecord`, la sérialisation Parquet, la taxonomie des codes d'erreur (`VAL_ERR_*`) et le non-blocage du flux.
- **Transformateurs Métiers** : 5 tests couvrant chacun des transformateurs de données Silver.
- **CLI Typer** : 5 tests validant les sous-commandes sans argument (exit code 0), les drapeaux d'aide et les options d'entités.

### Tier 2 : Cas Limites et Frontières ($\ge 5$ cas par entité)
- **Rejet des Champs Inconnus (`extra="forbid"`)** : Rejet immédiat sous validation Pydantic v2 pour toutes les entités.
- **Typage Strict (`strict=True`)** : Rejet des coercitions silencieuses (chaînes pour entiers/booléens/flottants).
- **Immuabilité (`frozen=True`)** : Rejet de toute réaffectation d'attribut après instanciation.
- **Veto Biologique Absolu (`INV-02`)** : Rejet formel en quarantaine de toute tentative d'association d'une grossesse à un patient masculin (`gender == 'male'`).
- **Contraintes de Posologie et Bornes Physiologiques** :
  - Médicaments : Rejet strict si `quantity <= 0` ou `duration_days <= 0`.
  - Vaccinations : Rejet strict si `dose_number < 1` ou `dose_number > 5`.
  - Grossesses : Rejet strict si `gestational_age_weeks < 1.0` ou `> 45.0`.
  - FOSA : Rejet strict si `pyramid_level < 1` ou `> 4`.
  - Indicateurs DHIS2 : Rejet strict si `value < 0`.
- **Gestion des Sentinelles et `NaN`** : Conversion transparente des sentinelles et des `NaN` flottants vers `None` sans corruption textuelle `"nan"`.

### Tier 3 : Interactions Combinatoires & Lots Mixtes
- **Routage Simultané** : Traitement d'un lot combinant des enregistrements valides et invalides, assurant que les données saines intègrent `data/canonical/` pendant que les anomalies sont répertoriées dans `canonical_quarantine.parquet` sans rupture de traitement.
- **Réparation des 28 Sentinelles Vaccinales** : Dérivation déterministe du `facility_id` authentique depuis la consultation parente (`encounters.parquet`) pour réparer les codes sentinelles résiduels (`-1`, `999`, `-999`, `NA`, `ND`, `INCONNU`).
- **Corrélation Multi-Tables SMI** : Jointure des diagnostics maternels (`Z34.0`, `O80`), observations d'âge gestationnel (`11884-4`) et ordonnances d'acide folique (`B03AA07`) pour construire les épisodes de grossesse unifiés.

### Tier 4 : Scénarios Réels sur l'Intégralité du Dataset Silver
- **Transformation Complète du Lakehouse** : Exécution sur les 1 015 patients, 185 structures FOSA, 1 302 consultations, 1 302 diagnostics, 1 800 observations, 1 302 ordonnances, 305 vaccinations et 5 280 agrégats DHIS2.
- **Conformité Pydantic 100%** : Relecture intégrale des tables Parquet produites dans `data/canonical/` et validation par `model_validate` garantissant zéro enregistrement non conforme.
- **Idempotence Bit-à-Bit** : Deux exécutions successives produisent rigoureusement le même volume d'enregistrements et des sorties Parquet stables.

---

## 3. Commandes d'Exécution

### Exécution de la Suite Étape 9 (Mode Progressif)
```bash
uv run pytest tests/test_canonical_models.py tests/test_canonical_quarantine.py tests/test_canonical_transformers.py tests/test_canonical_pipeline.py tests/test_cli_canonical.py -v
```

### Exécution en Mode Strict (Jalon M5 / Audit)
```bash
STRICT_E2E=1 uv run pytest tests/test_canonical_models.py tests/test_canonical_quarantine.py tests/test_canonical_transformers.py tests/test_canonical_pipeline.py tests/test_cli_canonical.py -v
```

### Exécution Globale de Non-Régression (Étapes 0 à 9)
```bash
uv run pytest
```

### Contrôle Linters et Formatage Ruff
```bash
uv run ruff check tests/test_canonical_*.py tests/test_cli_canonical.py
uv run ruff format --check tests/test_canonical_*.py tests/test_cli_canonical.py
```

---

## 4. Recommandations et Points de Vigilance pour les Implémenteurs

1. **Jalon M1 (`src/canonical_model/base.py`, `models.py`, `__init__.py`)** :
   - Veiller à configurer `ConfigDict(strict=True, extra="forbid", frozen=True, validate_assignment=True)` sur `CanonicalBaseModel`.
   - Exporter les 9 modèles sous leur dénomination canonique et leurs alias français (`Patient`, `Structure`, `Consultation`, `Diagnostic`, `Examen`, `Médicament`/`Medicament`, `Vaccination`, `Grossesse`, `IndicateurAgrege`).
2. **Jalon M2 (`src/canonical_model/quarantine.py`)** :
   - Respecter les codes de taxonomie `VAL_ERR_*` (`VAL_ERR_PYDANTIC`, `VAL_ERR_MISSING_KEY`, `VAL_ERR_EXTRA_FIELD`, `VAL_ERR_RANGE`, `VAL_ERR_CLINICAL_CONSISTENCY`, etc.).
   - Assurer la création automatique des dossiers parents lors de `quarantine_manager.save()`.
3. **Jalon M3 (`src/canonical_model/transformers/`, `pipeline.py`)** :
   - Implémenter la réparation déterministe des 28 sentinelles de `facility_id` dans `immunizations.parquet` en s'appuyant sur le dictionnaire des consultations parentes.
   - Intégrer le veto INV-02 interdisant la création d'entités `CanonicalPregnancy` pour des patients masculins.
4. **Jalon M4 (`src/cli.py`)** :
   - Compléter `canonical_app` pour supporter les options `--silver-dir`, `--output-dir`, `--quarantine-dir`, `--entity` et `--dry-run` avec exécution par défaut sans argument (exit code 0).
