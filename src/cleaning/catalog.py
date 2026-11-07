"""Catalogue des règles de nettoyage et normalisation Silver.

Fournit le chargement dynamique depuis config/cleaning_rules.yaml et
les méthodes de consultation par identifiant, catégorie, table ou colonne.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from src.cleaning.schemas import CleaningRuleConfig

logger = logging.getLogger(__name__)

DEFAULT_RULES_PATH = Path("config/cleaning_rules.yaml")


class CleaningRulesCatalog:
    """Gestionnaire et registre central des règles de nettoyage du pipeline Silver."""

    def __init__(
        self,
        rules: list[CleaningRuleConfig] | None = None,
        rules_path: Path | str | None = None,
    ) -> None:
        self._rules_by_id: dict[str, CleaningRuleConfig] = {}
        self._rules_list: list[CleaningRuleConfig] = []

        if rules is not None:
            for rule in rules:
                self._add_rule(rule)
        else:
            path = Path(rules_path) if rules_path is not None else DEFAULT_RULES_PATH
            if path.exists():
                self._load_from_yaml(path)
            else:
                logger.warning("Fichier de règles de nettoyage introuvable : %s", path)

    def _add_rule(self, rule: CleaningRuleConfig) -> None:
        self._rules_by_id[rule.rule_id] = rule
        self._rules_list.append(rule)

    def _load_from_yaml(self, path: Path) -> None:
        with open(path, encoding="utf-8") as f:
            data: dict[str, Any] = yaml.safe_load(f) or {}

        raw_rules = data.get("rules", [])
        for item in raw_rules:
            if isinstance(item, dict):
                rule = CleaningRuleConfig(**item)
                self._add_rule(rule)
        logger.info(
            "Catalogue de nettoyage chargé : %d règles depuis %s",
            len(self._rules_list),
            path,
        )

    @property
    def rules(self) -> list[CleaningRuleConfig]:
        """Retourne la liste de toutes les règles cataloguées."""
        return list(self._rules_list)

    def get_rule(self, rule_id: str) -> CleaningRuleConfig | None:
        """Récupère une règle par son identifiant unique (ex. RULE-DATE-001)."""
        return self._rules_by_id.get(rule_id)

    def list_rules(self, category: str | None = None) -> list[CleaningRuleConfig]:
        """Liste les règles actives, filtrées optionnellement par catégorie."""
        if category is None:
            return list(self._rules_list)
        return [r for r in self._rules_list if r.category == category]

    def get_rules_for_table(self, table_name: str) -> list[CleaningRuleConfig]:
        """Retourne les règles applicables à une table donnée (ou 'all')."""
        return [
            r
            for r in self._rules_list
            if r.enabled and (table_name in r.target_tables or "all" in r.target_tables)
        ]

    def get_rules_for_column(self, table_name: str, column_name: str) -> list[CleaningRuleConfig]:
        """Retourne les règles applicables à une colonne spécifique d'une table."""
        return [
            r
            for r in self.get_rules_for_table(table_name)
            if not r.target_columns or column_name in r.target_columns
        ]


def load_rules_catalog(path: Path | str | None = None) -> CleaningRulesCatalog:
    """Charge le catalogue de règles depuis le chemin spécifié ou la configuration par défaut."""
    return CleaningRulesCatalog(rules_path=path)


def load_catalog(path: Path | str | None = None) -> CleaningRulesCatalog:
    """Alias pour load_rules_catalog."""
    return load_rules_catalog(path)
