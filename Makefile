# ==============================================================================
# Makefile fhir-pipeline (Plateforme FHIR Togo)
# Commandes centrales pour développement, tests, lint et déploiement.
# Prérequis : uv (https://docs.astral.sh/uv/)
# ==============================================================================

.PHONY: help install sync lint test test-cov demo demo-quick report security-scan \
        ig-build ig-validate ig-publish docker-up docker-down clean-raw \
        bronze silver matching canonical terminology fhir omop export-ai all-steps

# Couleurs pour l'affichage
GREEN  := \033[0;32m
YELLOW := \033[0;33m
BLUE   := \033[0;34m
NC     := \033[0m # No Color

PYTHON := uv run python
PIPELINE := uv run pipeline

help: ## Afficher l'aide des commandes disponibles
	@echo "$(BLUE)fhir-pipeline$(NC) Commandes Makefile disponibles :"
	@echo ""
	@awk 'BEGIN {FS = ":.*##"; printf "    $(YELLOW)%-22s$(NC) %s\n", "Commande", "Description"} /^[a-zA-Z_-]+:.*?##/ { printf "    $(YELLOW)%-22s$(NC) %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# ==============================================================================
# Installation et environnement
# ==============================================================================

install: ## Installer les dépendances et l'environnement Python 3.11
	uv python install 3.11 && uv sync --frozen

sync: ## Synchroniser l'environnement avec uv.lock
	uv sync

# ==============================================================================
# Qualité de code et tests
# ==============================================================================

lint: ## Linter le code avec ruff (src + tests)
	uv run ruff check src tests
	uv run ruff format --check src tests

lint-fix: ## Corriger automatiquement les problèmes de lint et de formatage
	uv run ruff check --fix src tests
	uv run ruff format src tests

test: ## Lancer la suite de tests pytest
	uv run pytest

test-cov: ## Lancer les tests avec couverture de code (seuil >= 80 %)
	uv run pytest --cov=src --cov-report=term-missing --cov-fail-under=80

security-scan: ## Analyser le dépôt pour détecter les secrets (gitleaks + secret_scanner)
	uv run pipeline security scan-secrets --strict

# ==============================================================================
# Démo rapide (hors-ligne, 100 patients)
# ==============================================================================

demo-quick: ## Exécuter le pipeline complet sur 100 patients synthétiques (~45 s)
	$(PIPELINE) report before-after --from-clean --patients 100 --seed 42

demo: ## Exécuter le pipeline complet sur 1 000 patients synthétiques (seed = 42)
	$(PIPELINE) report before-after --from-clean --patients 1000 --seed 42

# ==============================================================================
# Guide d'Implémentation FHIR Togo (SUSHI)
# ==============================================================================

ig-build: ## Compiler l'IG FHIR Togo (FSH → JSON) via SUSHI (Docker)
	$(PIPELINE) ig build --docker

ig-validate: ## Valider les profils nationaux togolais contre l'IG Togo
	$(PIPELINE) ig validate

ig-publish: ## Publier le site statique HTML de l'IG Togo (GitHub Pages)
	$(PIPELINE) ig publish

# ==============================================================================
# Infrastructure Docker (OpenHIE + HAPI FHIR + OMOP)
# ==============================================================================

docker-up: ## Démarrer la pile conteneurisée OpenHIE (HAPI FHIR, OpenHIM, PostgreSQL, MongoDB)
	docker compose up -d

docker-down: ## Arrêter la pile conteneurisée
	docker compose down

infra-status: ## Afficher le statut des conteneurs Docker
	$(PIPELINE) infra status

# ==============================================================================
# Étapes du pipeline Medallion (CLI Typer)
# ==============================================================================

bronze: ## Convertir les données brutes en tables Parquet typées (couche Bronze)
	$(PIPELINE) raw ingest && $(PIPELINE) bronze convert && $(PIPELINE) bronze validate

silver: ## Nettoyer et normaliser les données (couche Silver, 10 règles YAML)
	$(PIPELINE) silver clean && $(PIPELINE) silver report

matching: ## Réconciliation d'identité patient (Master Patient Index, Splink 5)
	$(PIPELINE) matching run && $(PIPELINE) matching audit

canonical: ## Transformer les données Silver en modèle canonique Pydantic v2
	$(PIPELINE) canonical transform && $(PIPELINE) canonical validate

terminology: ## Alignement terminologique (CIM-10, SNOMED, LOINC, ATC, 3 niveaux)
	$(PIPELINE) terminology map && $(PIPELINE) terminology export-conceptmaps

fhir: ## Générer et valider les Bundles FHIR R4 Togo (9 profils IG)
	$(PIPELINE) fhir generate && $(PIPELINE) fhir validate && $(PIPELINE) fhir export-dhis2

omop: ## Charger et auditer l'entrepôt OMOP CDM 5.4 (DQD / Achilles)
	$(PIPELINE) omop init && $(PIPELINE) omop transform --target both && $(PIPELINE) omop dqd

export-ai: ## Générer les exports IA Parquet + CSV + Datasheet éthique
	$(PIPELINE) export-ai generate && $(PIPELINE) export-ai datasheet

all-steps: ## Exécuter l'intégralité des 18 étapes déterministes (de bout en bout)
	$(MAKE) bronze
	$(MAKE) silver
	$(MAKE) matching
	$(MAKE) canonical
	$(MAKE) terminology
	$(MAKE) fhir
	$(MAKE) omop
	$(MAKE) export-ai
	$(MAKE) report

report: ## Générer le rapport comparatif Avant / Après (Étape 18)
	$(PIPELINE) report before-after --from-clean

# ==============================================================================
# Nettoyage et maintenance
# ==============================================================================

clean-raw: ## Supprimer les données de la couche RAW (à utiliser avec précaution)
	@read -p "Supprimer data/raw/ ? (y/N) " confirm && [ "$$confirm" = "y" ] || exit 1
	rm -rf data/raw/*

clean-cache: ## Nettoyer les caches Python et uv
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null; true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null; true
