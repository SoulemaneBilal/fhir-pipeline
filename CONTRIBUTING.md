# Guide de contribution fhir-pipeline

Merci de votre intérêt pour **fhir-pipeline** ! Ce document décrit comment contribuer au projet de standardisation et d'interopérabilité de données de santé (Togo).

---

## 1. Code de conduite

En contribuant, vous adhérez aux principes de respect, d'inclusion et de bienveillance. Toute contribution doit respecter la confidentialité des données de santé : **aucune donnée réelle de patient ne doit jamais être ajoutée à ce dépôt** (toutes les données sont synthétiques, `seed = 42`).

---

## 2. Prérequis

- **Linux, macOS ou WSL2**
- [`uv`](https://docs.astral.sh/uv/) (gestionnaire de paquets Python)
- Python 3.11 (géré automatiquement par `uv`)
- *(Optionnel)* Docker Engine 24+ et Docker Compose v2+ pour l'infrastructure OpenHIE

Installation :
```bash
uv python install 3.11 && uv sync --frozen
```

---

## 3. Workflow de contribution

### 3.1 Fork et branche

1. Forkez le dépôt sur GitHub.
2. Créez une branche depuis `main` :
   ```bash
   git checkout -b feat/ma-fonctionnalite
   # ou
   git checkout -b fix/mon-correction
   ```
3. Travaillez sur votre branche, puis soumettez une Pull Request vers `main`.

### 3.2 Convention de nommage des branches

| Préfixe | Usage |
|---------|-------|
| `feat/` | Nouvelle fonctionnalité |
| `fix/` | Correction de bug |
| `docs/` | Documentation uniquement |
| `refactor/` | Refactoring sans changement de comportement |
| `test/` | Ajout ou modification de tests |
| `security/` | Correction ou audit de sécurité |

### 3.3 Commit

Utilisez des messages de commit clairs, de préférence en français ou en anglais :

```
feat(cli): ajouter la commande pipeline security check-env
fix(cleaning): corriger la règle de date ISO 8601 pour les années bissextiles
docs(readme): clarifier le quickstart à 100 patients
```

---

## 4. Standards de qualité

Avant de soumettre une PR, vérifiez les points suivants :

| Vérification | Commande |
|--------------|----------|
| Lint (ruff) | `make lint` |
| Format | `uv run ruff format --check src tests` |
| Tests | `make test` |
| Couverture (≥ 80 %) | `make test-cov` |
| Scan de secrets | `make security-scan` |

Aucun secret (mot de passe, clé API, token) ne doit être committé. Le fichier `.env.example` sert de gabarit ; les vrais secrets vont dans `.env` (ignoré par Git).

---

## 5. Structure du dépôt

```
src/              # Code source (16 sous-packages : ingestion, cleaning, matching, ...)
tests/            # Suite de tests pytest (unitaires, intégration, e2e)
config/           # Règles déclaratives YAML (nettoyage, mapping FHIR, OMOP, DQD, IA)
data/             # Couches Medallion (raw, bronze, silver, canonical, gold, quarantine)
docs/             # Documentation bilingue (fr/en), rapports, journal de décisions
ig/               # Guide d'Implémentation FHIR Togo (sources FSH, SUSHI)
docker/           # Pile conteneurisée OpenHIE (HAPI FHIR, OpenHIM, PostgreSQL, OMOP)
```

### 5.1 Ajout d'une nouvelle commande CLI

Les commandes CLI sont organisées par domaine dans `src/cli.py` (ou ses sous-modules si vous refactorisez). Chaque commande Typer doit :
- Avoir une `help` descriptive en français
- Valider ses entrées (plages, chemins de fichiers)
- Afficher un bilan clair avec `rich.Console` et `rich.Table`
- Support `--dry-run` quand cela est pertinent

---

## 6. Données et éthique

- **100 % des données sont synthétiques** (`seed = 42`) ou issues de référentiels publics agrégés.
- Aucune donnée personnelle de santé (PHI/PII) réelle ne doit être ajoutée.
- Les exports IA sont pseudonymisés (HMAC-SHA256 salé par domaine) et audités (zéro identifiant direct).

Consultez [`docs/conformite_protection_donnees.md`](docs/conformite_protection_donnees.md) pour le cadre légal (Loi togolaise 2019-014, Convention de Malabo, RGPD).

---

## 7. Revues de code

Toute PR doit être révisée par au moins un mainteneur. Les points d'attention :

- Pas de régression sur les 1 494 tests existants
- Couverture de ligne ≥ 80 % (seuil CI)
- Pas d'alerte secret (gitleaks + secret_scanner)
- Documentation mise à jour si changement de comportement utilisateur

---

## 8. Licence

- **Code** : Apache License 2.0 ([LICENSE](LICENSE))
- **Données synthétiques et documentation** : CC BY 4.0 ([LICENSE-DATA](LICENSE-DATA))
- **Guide d'Implémentation FHIR Togo (`ig/`)** : CC0-1.0

---

## 9. Contact

Pour toute question, ouvrez une [issue GitHub](https://github.com/SoulemaneBilal/fhir-pipeline/issues) ou contactez l'équipe du projet.

Merci pour votre contribution ! 🩺