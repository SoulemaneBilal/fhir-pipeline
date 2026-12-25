# Source de vérité unique — Validateurs FHIR & OMOP

> **P0 Critique (correction.md §3.1)** — Ce document déclare explicitement quels outils constituent la **source de vérité de référence** pour la validation HL7 FHIR R4 et l'audit qualité OMOP CDM 5.4, afin d'éviter toute divergence silencieuse entre deux implémentations.

---

## 1. Principe directeur

Aucune décision de conformité ne doit reposer exclusivement sur une implémentation Python "maison". Les outils officiels des organismes de standardisation (HL7 pour FHIR, OHDSI pour OMOP) sont la **source de vérité de référence**. Les implémentations Python du dépôt sont des **vérifications rapides locales / CI** (`fast checks`) destinées à l'intégration continue et au développement hors-ligne, et doivent rester cohérentes avec les outils officiels.

---

## 2. HL7 FHIR R4 — Validation des ressources et Bundles

| Composant | Rôle | Statut | Fichier |
|-----------|------|--------|---------|
| **`validator_cli.jar` (HL7 Java)** | Source de vérité de référence | **Officielle** | `bin/validator_cli.jar` |
| `hl7_runner.py` — mode `hl7_java` | Pilote du JAR officiel en sous-processus | Interface vers la référence | `src/validation/hl7_runner.py` |
| `hl7_runner.py` — mode `togo_ig_local` | Validation structurelle `fhir.resources.R4B` + profils IG Togo | **Fast check Python** (CI/hors-ligne) | `src/validation/hl7_runner.py` |
| `src/ig/validator.py` | `ResourceValidator` utilisé par le mode local | **Fast check Python** | `src/ig/validator.py` |

**Règle** : En cas de divergence entre le mode `hl7_java` (JAR officiel) et le mode `togo_ig_local` (Python), c'est le résultat du JAR HL7 qui fait foi. Le mode local ne doit jamais être utilisé pour valider en production sans cross-check périodique contre le JAR.

---

## 3. OMOP CDM 5.4 — Qualité DQD & caractérisation Achilles

| Composant | Rôle | Statut | Fichier |
|-----------|------|--------|---------|
| **Conteneur R OHDSI** (`run_achilles_dqd.R`) | Source de vérité de référence | **Officielle** | `docker/ohdsi/run_achilles_dqd.R` |
| `src/omop_etl/dqd.py` — moteur `duckdb_kahn` | Contrôles DQD (cadre de Kahn) en SQL DuckDB | **Fast check Python** (CI/hors-ligne) | `src/omop_etl/dqd.py` |
| `src/omop_etl/achilles.py` | 21 analyses OHDSI Achilles en SQL DuckDB | **Fast check Python** | `src/omop_etl/achilles.py` |
| `--engine ohdsi_r` | Invoque le conteneur R OHDSI officiel | Interface vers la référence | `src/omop_etl/dqd.py` |

**Règle** : En cas de divergence entre le moteur Python (`duckdb_kahn`) et le moteur R OHDSI (`ohdsi_r`), c'est le résultat R OHDSI qui fait foi. Le moteur Python est un fast check destiné à l'exécution hors-ligne et à la CI.

---

## 4. Moteur utilisé par défaut

| Domaine | Moteur par défaut (CI/hors-ligne) | Moteur de référence (production) |
|---------|-----------------------------------|----------------------------------|
| FHIR validation | `togo_ig_local` (Python) | `hl7_java` (JAR HL7) |
| OMOP DQD | `duckdb_kahn` (Python) | `ohdsi_r` (R OHDSI) |

Les commandes CLI exposent ces choix via les options `--engine` :
- `pipeline fhir validate --engine hl7` → force le JAR HL7 officiel
- `pipeline omop dqd --engine ohdsi_r` → force le conteneur R OHDSI

---

## 5. Test de cohérence (fast check vs référence)

Un test d'intégration (`tests/test_source_of_truth_coherence.py`) compare, sur un **jeu témoin indépendant** (données synthétiques ne provenant pas de `src/generation/`), les résultats des implémentations Python contre les outils officiels.

**Objectif** : détecter toute divergence silencieuse > 0 entre :
- `togo_ig_local` vs `hl7_java` (nombre d'erreurs, ressources valides/invalides)
- `duckdb_kahn` vs `ohdsi_r` (taux de réussite DQD brut et ajusté, nombre de FAIL bloquants)

Ce test est exécuté en CI. Toute divergence non justifiée fait échouer le build.

---

## 6. Règles d'exploitation

1. **Développement local** : utiliser le moteur Python (rapide, pas de dépendance externe).
2. **CI / Pull Request** : utiliser le moteur Python, puis exécuter le test de cohérence contre les outils officiels si disponibles.
3. **Release / Production** : valider systématiquement avec le moteur de référence (JAR HL7 et/ou R OHDSI) avant tout déploiement.
4. **Divergence détectée** : ouvrir une issue `security/` ou `bug/`, documenter l'écart, et aligner l'implémentation Python sur la référence officielle.

---

## 7. Licence et données

Tous les jeux de test utilisés pour la cohérence sont synthétiques (`seed = 42`) ou issus de référentiels publics agrégés. Aucune donnée réelle de patient n'est impliquée.

---

## 8. Parité des ValueSets FHIR (Togo IG)

Le Guide d'Implémentation FHIR Togo définit deux familles de ressources `ValueSet` :

| Dossier | Rôle | Type de définition | Généré par |
|---------|------|-------------------|------------|
| `ig/fsh-generated/resources/ValueSet-*.json` | Définitions *source* de l'IG | `compose` avec référence au CodeSystem (sans codes explicites) | SUSHI (FSH → JSON) |
| `terminology/valuesets/vs-togo-*.json` | *Expansions* terminologiques | `compose` avec liste complète des `concept[].code` et `.display` | `src/terminology/fhir_exports.py` |

**Règle de parité** : Les 7 ValueSets communs doivent exister dans les deux dossiers avec les mêmes métadonnées essentielles (`name`, `title`, `url`, `status`). Les différences structurelles suivantes sont attendues et **ne constituent pas une divergence bloquante** :

- `id` : UUID généré dans `terminology/valuesets/` vs nom lisible dans `ig/fsh-generated/`
- `version` : `"1.0.0"` explicite dans `terminology/valuesets/` vs absent dans `ig/fsh-generated/`
- Système CodeSystem : URL complète `.../CodeSystem/...` dans `terminology/valuesets/` vs URL abrégée `.../cs/...` dans `ig/fsh-generated/`
- `description` : légères différences de formulation entre les deux sources

**Commande de vérification** : `pipeline ig check-valuesets-parity`

Ce test compare :
1. La présence des 7 ValueSets dans les deux dossiers
2. L'égalité des métadonnées core (`name`, `title`, `description`, `url`, `status`, `version`)
3. La cohérence du système CodeSystem et la présence de codes dans les expansions

Toute divergence non structurelle (ex. `name` ou `title` différents) doit être corrigée pour maintenir la parité.
