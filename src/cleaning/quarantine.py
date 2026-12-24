"""Gestionnaire de quarantaine Silver isolant les lignes corrompues ou non résolvables.

Conforme à la spécification technique Étape 7 et AGENT.md Principe #6 :
- Isolation non bloquante des lignes non résolvables (clés primaires absentes, dates impossibles)
- Codes de motif codifiés (ERR_DATE_MALFORMED, ERR_MISSING_PRIMARY_KEY, etc.)
- Persistance au format Apache Parquet strict (SILVER_QUARANTINE_SCHEMA)

S'appuie sur le socle partagé :mod:`src.common.quarantine` pour la persistance
Parquet/JSONL et le chargement des enregistrements archivés.
"""

from __future__ import annotations

import contextlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.cleaning.schemas import SILVER_QUARANTINE_SCHEMA, QuarantineRecord
from src.common.quarantine import QuarantineManager as _CommonQuarantineManager

logger = logging.getLogger(__name__)

# Codes de motif codifiés
ERR_DATE_MALFORMED = "ERR_DATE_MALFORMED"
ERR_MISSING_PRIMARY_KEY = "ERR_MISSING_PRIMARY_KEY"
ERR_CORRUPT_RECORD = "ERR_CORRUPT_RECORD"
ERR_SCHEMA_VIOLATION = "ERR_SCHEMA_VIOLATION"


class _CountableInt(int):
    """Permet l'accès indifférent en propriété (int) ou en méthode callable ()."""

    def __call__(self) -> int:
        return int(self)


class SilverQuarantine:
    """Gestionnaire d'isolation et d'archivage des enregistrements en quarantaine.

    Délègue la persistance Parquet/JSONL au socle partagé
    :class:`src.common.quarantine.QuarantineManager` tout en conservant
    l'API spécifique à la couche Silver (schéma SILVER_QUARANTINE_SCHEMA,
    codes de motif, DataFrame avec raw_record_json).
    """

    def __init__(self, quarantine_dir: Path | str | None = None) -> None:
        self.quarantine_dir = Path(quarantine_dir) if quarantine_dir is not None else None
        self._records: list[QuarantineRecord] = []
        # Socle partagé pour la persistance générique
        self._common_mgr = _CommonQuarantineManager(
            default_path=Path("data/quarantine/silver_quarantine.parquet")
        )

    @property
    def records(self) -> list[QuarantineRecord]:
        """Retourne les enregistrements de quarantaine en mémoire."""
        return list(self._records)

    def get_records(self) -> list[QuarantineRecord]:
        """Alias pour la propriété records."""
        return list(self._records)

    @property
    def quarantined_count(self) -> _CountableInt:
        """Nombre d'enregistrements en quarantaine (accessible en attribut ou appelable)."""
        return _CountableInt(len(self._records))

    def __len__(self) -> int:
        return len(self._records)

    def clear(self) -> None:
        """Vide le registre en mémoire."""
        self._records.clear()

    def quarantine_record(
        self,
        table_name: str,
        source_row: int,
        source_file: str,
        reason_code: str,
        error_message: str,
        raw_record: dict[str, Any],
        quarantined_at: str | None = None,
    ) -> QuarantineRecord:
        """Isole un enregistrement en quarantaine avec motif codifié et données brutes."""
        now_ts = quarantined_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        record = QuarantineRecord(
            table_name=table_name,
            source_row=int(source_row),
            source_file=str(source_file),
            reason_code=reason_code,
            error_message=error_message,
            raw_record=dict(raw_record),
            quarantined_at=now_ts,
        )
        self._records.append(record)
        logger.warning(
            "Ligne isolée en quarantaine : table=%s, ligne=%d, code=%s, err=%s",
            table_name,
            source_row,
            reason_code,
            error_message,
        )

        # Enregistrement également dans le socle commun (socle partagé)
        with contextlib.suppress(Exception):
            self._common_mgr.record(
                source_file=source_file,
                entity_type=table_name,
                reason_code=reason_code,
                error_message=error_message,
                source_row=int(source_row),
                raw_data=raw_record,
                quarantined_at=now_ts,
            )

        return record

    def quarantine_row(
        self,
        table_name: str,
        source_row: int,
        source_file: str,
        reason_code: str,
        error_message: str,
        raw_record: dict[str, Any],
        quarantined_at: str | None = None,
    ) -> QuarantineRecord:
        """Alias pour quarantine_record."""
        return self.quarantine_record(
            table_name=table_name,
            source_row=source_row,
            source_file=source_file,
            reason_code=reason_code,
            error_message=error_message,
            raw_record=raw_record,
            quarantined_at=quarantined_at,
        )

    def to_dataframe(self) -> pd.DataFrame:
        """Convertit le registre en DataFrame pandas selon le schéma SILVER_QUARANTINE_SCHEMA."""
        if not self._records:
            return pd.DataFrame(
                columns=[
                    "table_name",
                    "source_row",
                    "source_file",
                    "reason_code",
                    "error_message",
                    "raw_record_json",
                    "quarantined_at",
                ]
            ).astype({"source_row": "int64"})

        rows = []
        for r in self._records:
            rows.append(
                {
                    "table_name": r.table_name,
                    "source_row": int(r.source_row),
                    "source_file": r.source_file,
                    "reason_code": r.reason_code,
                    "error_message": r.error_message,
                    "raw_record_json": json.dumps(r.raw_record, ensure_ascii=False, default=str),
                    "quarantined_at": r.quarantined_at,
                }
            )

        df = pd.DataFrame(rows)
        df["source_row"] = df["source_row"].astype("int64")
        return df

    def save(self, output_dir: Path | str | None = None) -> Path:
        """Persiste les enregistrements isolés en Apache Parquet dans output_dir."""
        target_dir = (
            Path(output_dir)
            if output_dir is not None
            else (self.quarantine_dir or Path("data/quarantine"))
        )

        if target_dir.suffix == ".parquet":
            target_file = target_dir
            target_dir.parent.mkdir(parents=True, exist_ok=True)
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            target_file = target_dir / "silver_quarantine.parquet"

        df = self.to_dataframe()
        if not df.empty:
            df = df.sort_values(by=["table_name", "source_row"]).reset_index(drop=True)

        arrow_table = pa.Table.from_pandas(
            df,
            schema=SILVER_QUARANTINE_SCHEMA,
            preserve_index=False,
        )
        pq.write_table(
            arrow_table,
            target_file,
            compression="SNAPPY",
            use_dictionary=True,
        )
        logger.info(
            "Quarantaine Silver sauvegardée : %s (%d lignes)",
            target_file,
            len(df),
        )

        # Sauvegarde également dans le socle commun (miroir JSONL partagé)
        try:
            common_dir = Path("data/quarantine")
            common_dir.mkdir(parents=True, exist_ok=True)
            self._common_mgr.save(path=common_dir / "silver_quarantine.parquet")
        except Exception:
            # Le socle commun ne doit jamais bloquer le nettoyage Silver
            pass

        return target_file


# Alias de conformité
QuarantineManager = SilverQuarantine
