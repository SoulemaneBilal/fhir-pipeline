# Documentation — fhir-pipeline

Bienvenue dans l'espace documentaire du pipeline de standardisation et d'interopérabilité de données de santé (Togo).

---

## 📖 Navigation rapide

### Documentation utilisateur
| Document | Description | Langue |
|----------|-------------|--------|
| [`README.md`](../README.md) | Guide de démarrage, architecture, quickstart | FR + EN |
| [`docs/fr/guide_reproduction.md`](docs/fr/guide_reproduction.md) | Guide détaillé de reproduction | FR |
| [`docs/en/reproduction_guide.md`](docs/en/reproduction_guide.md) | Guide détaillé de reproduction | EN |
| [`docs/fr/regles_mapping.md`](docs/fr/regles_mapping.md) | Règles de nettoyage et mapping | FR |
| [`docs/en/mapping_rules.md`](docs/en/mapping_rules.md) | Règles de nettoyage et mapping | EN |
| [`docs/conformite_protection_donnees.md`](docs/conformite_protection_donnees.md) | Conformité Loi togolaise 2019-014, Malabo, RGPD | FR |

### Architecture
| Document | Description |
|----------|-------------|
| [`docs/architecture_uri.md`](docs/architecture_uri.md) | Architecture URI des ressources FHIR |
| [`docs/architecture_openhie.md`](docs/architecture_openhie.md) | Architecture OpenHIE conteneurisée |
| [`docs/architecture_source_of_truth.md`](docs/architecture_source_of_truth.md) | Source de vérité unique FHIR / OMOP |

### Rapports générés
| Document | Description |
|----------|-------------|
| [`docs/reports/before_after_report.md`](docs/reports/before_after_report.md) | Rapport comparatif qualité Avant / Après |
| [`docs/reports/ai_datasheet.md`](docs/reports/ai_datasheet.md) | Fiche de données (Datasheet) pour l'IA |
| [`docs/reports/omop_dqd/dqd_report.md`](docs/reports/omop_dqd/dqd_report.md) | Rapport qualité OMOP CDM 5.4 (DQD / Kahn) |
| [`docs/reports/test_coverage_report.md`](docs/reports/test_coverage_report.md) | Rapport de couverture des tests |

### Gouvernance et décisions
| Document | Description |
|----------|-------------|
| [`docs/journal/DECISIONS.md`](docs/journal/DECISIONS.md) | Registre des décisions d'architecture (ADR D-01 à D-09) |
| [`docs/journal/A_VALIDER.md`](docs/journal/A_VALIDER.md) | Arbitrages en attente (VAL-001 à VAL-011) |
| [`docs/journal/JOURNAL.md`](docs/journal/JOURNAL.md) | Journal de bord du projet |

---

## 🗄️ Archive (documents de travail)

Les documents suivants sont des éléments de travail interne, conservés pour référence historique. Ils ne font pas partie de la documentation utilisateur officielle.

| Document | Description |
|----------|-------------|
| [`docs/archive/correction.md`](docs/archive/correction.md) | Audit des points faibles et plan de remédiation |
| [`docs/archive/definition_projet.md`](docs/archive/definition_projet.md) | Cahier des charges initial du projet |
| [`docs/archive/AGENT.md`](docs/archive/AGENT.md) | Instructions d'agent (interne) |

---

## 🚀 Démarrage rapide

Pour lancer le pipeline en une commande :

```bash
uv run pipeline report before-after --from-clean --patients 100 --seed 42
```

Pour le déploiement complet avec Docker (OpenHIE, HAPI FHIR, OMOP CDM) :

```bash
cp .env.example .env
docker compose up -d
uv run pipeline report before-after --from-clean
```

Plus de détails dans [`README.md`](../README.md).
