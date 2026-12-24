# Guide de Reproduction Pas-à-Pas (Exécution Externe depuis un Dépôt Vierge)

> **Données 100 % Synthétiques** : Toutes les cohortes cliniques et séries DHIS2 produites par ce guide sont algorithmiquement synthétiques (`seed = 42`). Aucune donnée réelle de patient ni aucun accès réseau vers un dossier médical réel n'est requis.

Ce guide permet à toute personne extérieure de cloner le dépôt et de reproduire intégralement le pipeline de bout en bout, soit en **une seule commande autonome hors ligne**, soit étape par étape avec l'infrastructure conteneurisée **OpenHIE / PostgreSQL OMOP CDM 5.4**.

---

## 1. Prérequis Système

- **Système d'exploitation** : Linux (Debian/Ubuntu/Fedora/RHEL), macOS ou WSL2
- **Gestionnaire Python** : [`uv`](https://docs.astral.sh/uv/) (`>= 0.4`) qui télécharge automatiquement **CPython 3.11** isolé
- **Optionnel (pour la pile serveur OpenHIE, SUSHI et PostgreSQL OMOP)** : **Docker Engine 24+** et **Docker Compose v2+**

Installation rapide de `uv` si absent :
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## 2. Clonage et Reproduction Complète en Une Seule Commande (Mode Hors Ligne)

Depuis un terminal vierge :

```bash
git clone https://github.com/SoulemaneBilal/fhir-pipeline.git
cd fhir-pipeline
uv python install 3.11
uv sync --frozen && uv run pipeline report before-after --from-clean
```

Cette commande unique :
1. Installe l'environnement verrouillé Python 3.11 (`uv.lock`) ;
2. Amorce automatiquement les **18 étapes déterministes hors ligne** (`N = 1 000` patients, `seed = 42`) : vérité terrain, agrégats DHIS2, dégradation multi-formats, ingestion Raw/Bronze, profilage 6D Bronze, nettoyage déclaratif Silver, profilage Silver, déduplication MPI Splink, modèle canonique Pydantic v2, alignement terminologique 3 niveaux, génération et validation des Bundles FHIR R4 Togo, ETL OMOP CDM 5.4, audit DQD Kahn, exports IA Parquet/CSV validés par Pandera et Datasheet ;
3. Régénère le rapport comparatif complet dans `docs/reports/before_after_report.md` et `docs/reports/before_after_report.json`.

**Variante rapide sur 100 patients (~45 secondes, identique à la CI)** :
```bash
uv run pipeline report before-after --from-clean --patients 100 --seed 42
```

---

## 3. Exécution Étape par Étape via la CLI Unifiée (`pipeline`)

Chaque couche du Lakehouse Medallion peut être invoquée indépendamment et de manière idempotente :

```bash
# 1. Référentiels géographiques (6 régions, 44 districts, 185 FOSA) & terminologies (< 1 Mo)
uv run pipeline reference validate-geography
uv run pipeline terminology validate-vocabularies

# 2. Vérité terrain synthétique (1 000 patients + 5 280 valeurs agrégées DHIS2)
uv run pipeline generation run --count 1000 --seed 42
uv run pipeline generation dhis2-demo --offline --seed 42

# 3. Dégradation contrôlée (16 règles réalistes : CSV, Excel, FHIR invalide, doublons)
uv run pipeline degradation apply --rate 0.15 --seed 42

# 4. Ingestion Raw (lecture seule SHA-256) et conversion Bronze Parquet
uv run pipeline raw ingest
uv run pipeline raw status --verify-hash
uv run pipeline bronze convert
uv run pipeline bronze validate
uv run pipeline bronze profile

# 5. Nettoyage déclaratif Silver (10 règles) et rapprochement MPI Splink
uv run pipeline silver clean
uv run pipeline silver validate
uv run pipeline silver report
uv run pipeline matching run
uv run pipeline matching audit

# 6. Modèle canonique Pydantic v2 et alignement terminologique à 3 niveaux
uv run pipeline canonical transform
uv run pipeline canonical validate
uv run pipeline terminology fetch-athena --offline
uv run pipeline terminology map
uv run pipeline terminology export-conceptmaps

# 7. Guide d'Implémentation FHIR Togo (SUSHI conteneurisé si Docker est actif)
uv run pipeline ig validate
uv run pipeline ig publish

# 8. Génération des Bundles FHIR R4 Togo, validation et export DHIS2 (JSON / ADX)
uv run pipeline fhir generate
uv run pipeline fhir validate
uv run pipeline fhir export-dhis2

# 9. ETL vers OMOP CDM 5.4 (DuckDB / Parquet local) et audit Data Quality Dashboard
uv run pipeline omop init --target duckdb
uv run pipeline omop transform --target duckdb
uv run pipeline omop dqd

# 10. Exports analytiques IA (Parquet prioritaires + CSV miroirs + contrats Pandera)
uv run pipeline export-ai generate
uv run pipeline export-ai datasheet

# 11. Rapport consolidé Avant/Après et audit de sécurité des secrets
uv run pipeline report before-after
uv run pipeline security scan-secrets --strict
```

---

## 4. Déploiement Complet Conteneurisé (OpenHIE + PostgreSQL OMOP CDM 5.4 + SUSHI)

Lorsque Docker est disponible, vous pouvez démarrer l'architecture serveur complète (PostgreSQL 15 double base `hapi_fhir` / `omop_cdm`, HAPI FHIR JPA R4, MongoDB et passerelle OpenHIM) :

```bash
# 1. Créer un fichier .env local avec des secrets générés aléatoirement (non suivi par Git)
cp .env.example .env
sed -i "s/CHANGE_ME_DEV_ONLY_POSTGRES_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_MONGO_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_OPENHIM_PASSWORD/$(openssl rand -hex 16)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_HAPI_BEARER_TOKEN/$(openssl rand -hex 24)/g" .env
sed -i "s/CHANGE_ME_DEV_ONLY_SALT_REPLACE_WITH_32_RANDOM_BYTES_MIN/$(openssl rand -hex 32)/g" .env

# 2. Compiler les profils FSH avec SUSHI dans Docker (ADR D-07)
uv run pipeline ig build --docker
uv run pipeline ig validate
uv run pipeline ig publish

# 3. Démarrer les conteneurs (liés exclusivement sur 127.0.0.1 pour la sécurité locale)
docker compose up -d
uv run pipeline infra status

# 4. Charger les Bundles FHIR R4 validés via la passerelle OpenHIM (ADR D-06)
uv run pipeline fhir load --use-openhim
uv run pipeline security verify-access-log

# 5. Initialiser et alimenter la base PostgreSQL dédiée omop_cdm (ADR D-05)
uv run pipeline omop init --target postgres
uv run pipeline omop transform --target both
uv run pipeline omop dqd
```

Pour arrêter proprement l'infrastructure locale :
```bash
docker compose down
```

---

## 5. Vérification Automatisée de la Qualité et de la Couverture

```bash
# Vérification du linter et du formatage Ruff (0 erreur attendue)
uv run ruff check . && uv run ruff format --check .

# Exécution du test E2E sur 100 patients synthétiques et des tests de propriétés
STRICT_E2E=1 uv run pytest tests/test_e2e_100_patients.py tests/test_rules_and_properties.py --no-cov -v

# Exécution de la suite complète (1 494 tests) avec mesure de couverture bloquante (>= 80 %)
STRICT_E2E=1 uv run pytest --cov=src --cov-report=term-missing
```
