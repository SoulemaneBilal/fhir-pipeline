"""Journal d'audit unitaire traçant 100% des modifications de cellules Silver.

Conforme à la spécification technique Étape 7 :
- Enregistrement unitaire pour chaque cellule modifiée (original -> nettoyé)
- Détection d'invariance : aucune écriture si la valeur est inchangée
- Persistance bivalente en Apache Parquet (schéma strict) et JSON Lines (NDJSON)
- Métriques statistiques et intégration avec le profilage qualité
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.cleaning.schemas import CLEANING_AUDIT_LOG_SCHEMA, CleaningAuditRecord

logger = logging.getLogger(__name__)


def _is_none_or_nan(val: Any) -> bool:
    """Vérifie si une valeur est nulle, NaN ou équivalent."""
    if val is None:
        return True
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return True
    try:
        if pd.isna(val) and not isinstance(val, (str, list, dict)):
            return True
    except (ValueError, TypeError):
        pass
    s = str(val)
    return s in ("<NA>", "nan", "None", "NaN")


def _values_are_equal(v1: Any, v2: Any) -> bool:
    """Compare deux valeurs de façon robuste en tenant compte des types et des nulls."""
    v1_null = _is_none_or_nan(v1)
    v2_null = _is_none_or_nan(v2)
    if v1_null and v2_null:
        return True
    if v1_null != v2_null:
        return False
    # Comparaison numérique si possible
    if isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
        return bool(v1 == v2)
    return str(v1) == str(v2)


class CleaningAuditLogger:
    """Collecteur et gestionnaire de traçabilité des modifications de données Silver."""

    def __init__(self) -> None:
        self._records: list[CleaningAuditRecord] = []

    @property
    def records(self) -> list[CleaningAuditRecord]:
        """Retourne la liste des enregistrements d'audit en mémoire."""
        return list(self._records)

    def get_records(self) -> list[CleaningAuditRecord]:
        """Alias pour la propriété records."""
        return list(self._records)

    @property
    def records_count(self) -> int:
        """Nombre total d'enregistrements d'audit."""
        return len(self._records)

    def __len__(self) -> int:
        return len(self._records)

    def clear(self) -> None:
        """Réinitialise la liste des enregistrements."""
        self._records.clear()

    def log_change(
        self,
        table_name: str,
        source_row: int,
        column_name: str,
        original_value: Any,
        cleaned_value: Any,
        rule_applied: str,
        timestamp: str | None = None,
    ) -> CleaningAuditRecord | None:
        """Enregistre une modification de cellule si et seulement si la valeur a changé."""
        if _values_are_equal(original_value, cleaned_value):
            return None

        record_ts = timestamp or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        record = CleaningAuditRecord(
            table_name=table_name,
            source_row=int(source_row),
            column_name=column_name,
            original_value=original_value,
            cleaned_value=cleaned_value,
            rule_applied=rule_applied,
            timestamp=record_ts,
        )
        self._records.append(record)
        return record

    def log_modification(
        self,
        table_name: str,
        source_row: int,
        column_name: str,
        original_value: Any,
        cleaned_value: Any,
        rule_applied: str,
        timestamp: str | None = None,
    ) -> CleaningAuditRecord | None:
        """Alias pour log_change."""
        return self.log_change(
            table_name=table_name,
            source_row=source_row,
            column_name=column_name,
            original_value=original_value,
            cleaned_value=cleaned_value,
            rule_applied=rule_applied,
            timestamp=timestamp,
        )

    def to_dataframe(self) -> pd.DataFrame:
        """Convertit les enregistrements en DataFrame pandas selon le schéma d'audit."""
        if not self._records:
            return pd.DataFrame(
                columns=[
                    "table_name",
                    "source_row",
                    "column_name",
                    "original_value",
                    "cleaned_value",
                    "rule_applied",
                    "timestamp",
                ]
            ).astype({"source_row": "int64"})

        data = [r.model_dump() for r in self._records]
        df = pd.DataFrame(data)
        df["source_row"] = df["source_row"].astype("int64")
        return df

    def summary(self) -> dict[str, Any]:
        """Génère une synthèse statistique des modifications journalisées."""
        if not self._records:
            return {
                "total_modifications": 0,
                "by_table": {},
                "by_rule": {},
                "by_column": {},
            }

        df = self.to_dataframe()
        return {
            "total_modifications": len(df),
            "by_table": df["table_name"].value_counts().to_dict(),
            "by_rule": df["rule_applied"].value_counts().to_dict(),
            "by_column": df.groupby(["table_name", "column_name"]).size().to_dict(),
        }

    def save_parquet(self, target: Path | str) -> Path:
        """Exporte le journal d'audit au format Apache Parquet déterministe."""
        target_path = Path(target)
        if target_path.is_dir() or target_path.suffix != ".parquet":
            target_path.mkdir(parents=True, exist_ok=True)
            target_file = target_path / "cleaning_audit_log.parquet"
        else:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_file = target_path

        df = self.to_dataframe()
        if not df.empty:
            df = df.sort_values(by=["table_name", "source_row", "column_name"]).reset_index(
                drop=True
            )

        arrow_table = pa.Table.from_pandas(
            df,
            schema=CLEANING_AUDIT_LOG_SCHEMA,
            preserve_index=False,
        )
        pq.write_table(
            arrow_table,
            target_file,
            compression="SNAPPY",
            use_dictionary=True,
        )
        logger.info(
            "Journal d'audit Parquet sauvegardé : %s (%d lignes)",
            target_file,
            len(df),
        )
        return target_file

    def save_jsonl(self, target: Path | str) -> Path:
        """Exporte le journal d'audit au format NDJSON / JSON Lines."""
        target_path = Path(target)
        if target_path.is_dir() or target_path.suffix not in (".jsonl", ".ndjson"):
            target_path.mkdir(parents=True, exist_ok=True)
            target_file = target_path / "cleaning_audit_log.jsonl"
        else:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_file = target_path

        with open(target_file, "w", encoding="utf-8") as f:
            for rec in self._records:
                f.write(rec.model_dump_json() + "\n")

        logger.info(
            "Journal d'audit JSONL sauvegardé : %s (%d lignes)",
            target_file,
            len(self._records),
        )
        return target_file

    def save_ndjson(self, target: Path | str) -> Path:
        """Alias pour save_jsonl."""
        return self.save_jsonl(target)

    def save(self, target: Path | str) -> tuple[Path, Path]:
        """Sauvegarde simultanément en Parquet et JSONL dans le répertoire spécifié.

        Si le chemin cible se termine explicitement par .parquet ou .jsonl,
        seul ce format est écrit pour respecter les appels ciblés.
        """
        target_path = Path(target)
        if target_path.suffix == ".parquet":
            p = self.save_parquet(target_path)
            return p, p
        if target_path.suffix in (".jsonl", ".ndjson"):
            j = self.save_jsonl(target_path)
            return j, j

        p = self.save_parquet(target_path / "cleaning_audit_log.parquet")
        j = self.save_jsonl(target_path / "cleaning_audit_log.jsonl")
        return p, j


# Alias de conformité
AuditLogger = CleaningAuditLogger
