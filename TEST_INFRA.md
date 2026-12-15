# Test Infrastructure Specification — Étape 11: Guide d'Implémentation FHIR « Togo »

## 1. Test Philosophy

The test infrastructure for **Étape 11** (*Guide d’implémentation FHIR « Togo »*) of the Togo Health Data Pipeline (`fhir-pipeline`) enforces the architectural, semantic, and clinical governance specifications defined in `AGENT.md` (§6, §10, §13), `ORIGINAL_REQUEST.md`, `PROJECT.md`, `technique.md` (Étape 11), `docs/architecture_uri.md`, and `ADR D-07`:

1. **Opaque-Box & Requirement-Driven Verification**:
   Tests are derived strictly from published specifications, national URIs (`src/terminology/uris.py`), HL7 FHIR R4 standards (`fhir.resources.R4B`), and requirements in `ORIGINAL_REQUEST.md`. Tests verify interface contracts and externally observable behaviors, without coupling to private implementation heuristics.

2. **Official HL7 FHIR R4 Structural Compliance (`fhir.resources.R4B`)**:
   All FHIR resources generated or tested (Patient, Encounter, Condition, Observation, Procedure, MedicationRequest, Immunization, Location, Organization) are rigorously validated using Pydantic-based `fhir.resources.R4B` models and Togo-specific constraints (slicing identifiers, UCUM coding, status enums).

3. **Progressive Testability & Strict Mode Gate (`STRICT_E2E=1`)**:
   - In standard mode (`uv run pytest tests/test_ig_e2e.py`), missing modules or FSH files not yet generated during initial implementation milestones skip cleanly (`pytest.skip`) without triggering false alarms, preserving zero regression on the existing 1,210 repository tests.
   - In strict mode (`STRICT_E2E=1 uv run pytest tests/test_ig_e2e.py`), all Étape 11 modules (`src.ig.builder`, `src.ig.publisher`, `src.ig.validator`, `ig/input/fsh/`, compiled StructureDefinitions) must be present, compilable, and pass with 100% success.

4. **100% Offline-First Conteneurization (ADR D-07)**:
   All SUSHI compilation and publication tests execute completely offline without internet dependencies, mounting the local package cache `/home/bi2l/.fhir/packages/` (`hl7.fhir.r4.core#4.0.1`, `hl7.fhir.uv.extensions.r4#5.4.0`, `hl7.terminology.r4#7.5.0`).

5. **Clinical Invariants & Semantic Integrity**:
   - **INV-01 (Traceability & Determinism)**: Identifiers use deterministic UUID v5 namespaces rooted in `http://interop-sante.gouv.tg/fhir`.
   - **INV-02 (Maternal & Gynecological Invariant)**: Pregnancy-related conditions and procedures (e.g., cesarean sections) strictly mandate female administrative gender (`gender == "female"`).
   - **LOINC + UCUM Mandatory Pairing**: Observations must include a valid LOINC code and mandatory UCUM units (`system = "http://unitsofmeasure.org"`).
   - **FOSA Pyramid & Geography**: Formations sanitaires (FOSA) must bind to the 4 pyramid levels (`CHU`, `CHR`, `Hospital`, `CMS`, `USP`) and official 6 regions / 44 districts (ADR D-08).

---

## 2. Feature Inventory & Traceability Matrix (Étape 11)

| Feature ID | Feature Name | Description | Source Requirement | Primary Test Location | Tiers Covered |
|---|---|---|---|---|---|
| **FEAT-IG-01** | Baseline Non-Regression | 1,210 existing tests pass 100% with 0 regressions, ruff clean | ORIGINAL_REQUEST | `test_ig_e2e.py` | Tier 1 |
| **FEAT-IG-02** | Synthèse Documentée Étapes 0 à 10 | Bilan exhaustif des étapes 0 à 10 vérifié dans `docs/journal/JOURNAL.md` | ORIGINAL_REQUEST R1 | `test_ig_e2e.py` | Tier 1 |
| **FEAT-IG-03** | Configuration IG & SUSHI | `ig/sushi-config.yaml` & `ig/ig.ini` (canonical `http://interop-sante.gouv.tg/fhir`, package `togo.fhir.ig`) | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-04** | Profil TogoPatient | Profil national patient avec slicing multi-identifiants (MPI, IPP local, NNI) et contraintes démographiques | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-05** | Profil TogoEncounter | Profil consultation/hospitalisation/urgence avec périodes ordonnées et références structurées | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-06** | Profil TogoCondition | Diagnostics cliniques des 9 pathologies prioritaires en double codage CIM-10 / SNOMED CT | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-07** | Profil TogoObservation | Constantes vitales et biologie LOINC avec unités UCUM obligatoires | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-08** | Profil TogoProcedure | Actes médico-chirurgicaux et chirurgies obstétricales (césariennes, accouchements SMI) | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-09** | Profil TogoMedicationRequest | Prescriptions thérapeutiques selon nomenclature ATC OMS et protocoles essentiels | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-10** | Profil TogoImmunization | Vaccinations du calendrier officiel PEV Togo avec numéros de dose et flacon | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-11** | Profil TogoLocation | Formations sanitaires physiques FOSA géoréférencées (GPS) et catégorisées sur 4 niveaux | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-12** | Profil TogoOrganization | Entités administratives de santé (MSHP, DRS, districts) avec hiérarchie administrative `partOf` | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-13** | Extension Précision Âge Estimé | Extension `estimated-age-precision` sur `birthDate` (`EXACT`, `YEAR_ONLY`, `ESTIMATED`) | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-14** | Extension Identifiant Local FOSA | Extension `local-facility-identifier` sur Location et Organization | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-15** | Extension District Sanitaire | Extension `health-district-reference` sur Location et Patient reliant aux 44 districts | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-16** | Extension Modalité Consentement | Extension `consent-mode` sur Patient et Encounter | SYNTHESE_PROJET | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-17** | CodeSystems & ValueSets Français | 15 ressources terminologiques en français (pyramide FOSA, régions, districts, pathologies, PEV) | ORIGINAL_REQUEST R2 | `test_ig_profiles.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-18** | Moteur Compilation SUSHI | Module `src/ig/builder.py` exécutant SUSHI via conteneur avec cache local FHIR monté | ORIGINAL_REQUEST R3 | `test_ig_builder.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-19** | Moteur Publication IG | Module `src/ig/publisher.py` exécutant IG Publisher conteneurisé | ORIGINAL_REQUEST R3 | `test_ig_builder.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-20** | CLI Typer `ig build` & `publish` | Commandes CLI opérationnelles avec codes retour 0, options `--docker` et chemins paramétrables | ORIGINAL_REQUEST R3 | `test_cli_ig.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-21** | Moteur de Validation Ressources | Module `src/ig/validator.py` validant les ressources contre les StructureDefinitions de l'IG | ORIGINAL_REQUEST R4 | `test_ig_validator.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-22** | CLI Typer `ig validate` | Commande CLI opérationnelle validant les ressources de référence et affichant le rapport | ORIGINAL_REQUEST R4 | `test_cli_ig.py`, `test_ig_e2e.py` | Tier 1, Tier 2 |
| **FEAT-IG-23** | Validation Ressources « Or » | Validation formelle des jeux de données de référence contre les profils Togo | ORIGINAL_REQUEST R4 | `test_ig_validator.py`, `test_ig_e2e.py` | Tier 1, Tier 4 |
| **FEAT-IG-24** | E2E Cross-Feature Interactions | Chaînes complètes de prise en charge clinique et cohérence référentielle inter-ressources | ORIGINAL_REQUEST | `test_ig_e2e.py` | Tier 3 |
| **FEAT-IG-25** | Scénarios Cliniques Réels | Cas cliniques emblématiques (Paludisme Kara, PEV Lomé, Césarienne CHU Sylvanus Olympio) | ORIGINAL_REQUEST | `test_ig_e2e.py` | Tier 4 |

---

## 3. Test Architecture

### 3.1 4-Tier Test Methodology

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Tier 1 : Feature Coverage (Happy Path)                                      │
│ - 9 Profils FHIR R4 (TogoPatient, Encounter, Condition, Observation,        │
│   Procedure, MedicationRequest, Immunization, Location, Organization)       │
│ - 4 Extensions nationales, 15 CodeSystems & ValueSets en français           │
│ - sushi-config.yaml, ig.ini, build/publish/validate engines, Typer CLI      │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Tier 2 : Boundary & Corner Cases (Robustesse & Erreurs)                     │
│ - Cardinalités obligatoires manquantes, codes inconnus, formats invalides   │
│ - Inversions chronologiques de périodes (start > end)                       │
│ - Valeurs hors bornes GPS, unités UCUM absentes ou invalides                │
│ - Invariant INV-02 violé (césarienne ou grossesse chez patient masculin)    │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Tier 3 : Cross-Feature Interactions (Interdépendances)                      │
│ - Chaîne complète Patient -> Encounter -> Condition -> Observation ->      │
│   Procedure -> MedicationRequest                                            │
│ - Hiérarchie administrative : MSHP -> DRS -> District -> FOSA (Location)   │
│ - Cohérence des ValueSets français au travers de tous les profils           │
│ - Validation de Transaction Bundles multi-ressources cohésifs               │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Tier 4 : Real-World Clinical Scenarios (Épidémiologie & Référentiels Togo)  │
│ - Scénario A : Paludisme simple au CMS Kara-Sud + prescription ACT          │
│ - Scénario B : Cascade vaccinale PEV du nourrisson à l'USP Bé-Kpota (Lomé)  │
│ - Scénario C : Césarienne d'urgence SMI au CHU Sylvanus Olympio             │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 3.2 Layout des Fichiers de Tests

```
tests/
├── test_ig_e2e.py             # Suite E2E Principale (Tiers 1, 2, 3, 4 complets)
├── test_ig_profiles.py        # Tests dédiés aux profils FSH & StructureDefinitions
├── test_ig_builder.py         # Tests du moteur SUSHI & IG Publisher (Docker offline)
├── test_ig_validator.py       # Tests du moteur de validation ResourceValidator
└── test_cli_ig.py             # Tests d'intégration des commandes CLI Typer pipeline ig *
```

### 3.3 Commandes d'Exécution

```bash
# 1. Exécution de la suite E2E complète (mode standard)
uv run pytest tests/test_ig_e2e.py -v

# 2. Exécution de l'ensemble de la suite Étape 11
uv run pytest tests/test_ig_*.py tests/test_cli_ig.py -v

# 3. Exécution en mode strict (après implémentation M2-M4)
STRICT_E2E=1 uv run pytest tests/test_ig_e2e.py -v

# 4. Vérification de non-régression sur tout le dépôt
uv run pytest

# 5. Contrôle qualité et conformité du code
uv run ruff check .
uv run ruff format --check .
```

---

## 4. Real-World Application Scenarios (Tier 4)

### Scénario A : Paludisme Simple au CMS Kara-Sud avec Prescription d'ACT
- **Contexte** : Enfant de 8 ans reçu en consultation externe au Centre Médico-Social (CMS) Kara-Sud (District `TG-KAR-KOZ`, Région de la Kara).
- **Ressources impliquées** :
  - `Location` : CMS Kara-Sud (type `CMS`, GPS 9.549 N, 1.186 E, district `TG-KAR-KOZ`).
  - `Patient` : Démographie pédiatrique, date de naissance déclarée à l'année (`YEAR_ONLY`), MPI assigné.
  - `Encounter` : Consultation externe ambulatoire (`AMB`).
  - `Observation` : Fièvre à 39.2 °C (`8310-5`, `Cel`), TDR Paludisme positif à *Plasmodium falciparum* (`59408-5`).
  - `Condition` : Paludisme simple (Pathologie prioritaire `MALARIA`, CIM-10 `B50.9`, SNOMED CT `38362002`).
  - `MedicationRequest` : Artéméther/luméfantrine comprimés dispersibles (ATC `P01BF01`, 20/120mg).
- **Validation** : Rapprochement cohérent des identifiants, dates dans l'intervalle du séjour, codage valide.

### Scénario B : Cascade Vaccinale PEV à l'USP Bé-Kpota (Lomé)
- **Contexte** : Nourrisson de 6 semaines reçu en visite vaccinale de routine à l'Unité de Soins Périphérique (USP) Bé-Kpota (Grand Lomé).
- **Ressources impliquées** :
  - `Location` : USP Bé-Kpota (type `USP`, GPS 6.137 N, 1.242 E, district `TG-LOM-GOL`).
  - `Patient` : Nouveau-né, date de naissance exacte (`EXACT`), statut civil en cours.
  - `Encounter` : Consultation préventive pédiatrique (`AMB`).
  - `Immunization` (x4) : Pentavalent dose 1 (`PENTA`), Polio oral dose 1 (`VPO`), Pneumocoque conjugué dose 1 (`PCV13`), Rotavirus dose 1 (`ROTA`).
  - `Observation` : Poids 4.2 kg (`29463-7`, `kg`), Taille 54 cm (`8302-2`, `cm`).
- **Validation** : Vérification des numéros de dose (1), numéros de lots vaccinaux, cohérence des codes PEV Togo.

### Scénario C : Césarienne d'Urgence SMI au CHU Sylvanus Olympio (Lomé)
- **Contexte** : Patiente de 28 ans admise en urgence obstétricale pour travail dystocique au CHU Sylvanus Olympio (Lomé).
- **Ressources impliquées** :
  - `Location` : CHU Sylvanus Olympio (type `CHU`, GPS 6.136 N, 1.212 E).
  - `Organization` : Centre Hospitalier Universitaire Sylvanus Olympio (`partOf` MSHP).
  - `Patient` : Femme (`gender = "female"`), NNI `TG-NNI-19980612-0089`, MPI assigné.
  - `Encounter` : Hospitalisation d'urgence obstétricale (`EMER`).
  - `Condition` : Travail dystocique / obstruction mécanique (Pathologie prioritaire `SMI`, CIM-10 `O66.9`).
  - `Procedure` : Césarienne par incision basse (CCAM `JHGA002` / SNOMED CT `11466000`).
  - `Observation` : Score d'APGAR néonatal à 1 min (8) et à 5 min (10) (`9272-6`, `9274-2`).
  - `MedicationRequest` : Céfazoline prophylaxie (`J01DB04`) et Ocytocine utérotonique (`H01BB02`).
- **Validation Invariant INV-02** : Conformité stricte du genre féminin ; vérification qu'un patient masculin déclenche un rejet catégorique d'intégrité clinique.

---

## 5. Coverage Thresholds

| Catégorie | Cible / Seuil Minimal | Mécanisme de Contrôle |
|---|---|---|
| **Tier 1 (Feature Coverage)** | $\ge 25$ tests couvrant l'ensemble des 25 fonctionnalités | `test_ig_e2e.py`, `test_ig_profiles.py`, `test_ig_builder.py` |
| **Tier 2 (Boundary & Corner Cases)** | $\ge 25$ tests de cas limites et d'invariants stricts | `test_ig_e2e.py`, `test_ig_profiles.py`, `test_ig_validator.py` |
| **Tier 3 (Cross-Feature Interactions)** | $\ge 10$ tests de chaînes de soins et de bundles | `test_ig_e2e.py` |
| **Tier 4 (Real-World Scenarios)** | $\ge 3$ scénarios cliniques complets (Kara, Lomé, CHU SO) | `test_ig_e2e.py` |
| **Non-Régression Dépôt** | 100% de succès sur les 1 210 tests existants (0 régression) | `uv run pytest` |
| **Conformité Lint & Format** | 0 erreur, 0 avertissement | `uv run ruff check .` & `uv run ruff format --check .` |
