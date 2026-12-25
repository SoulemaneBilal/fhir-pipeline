"""Socle partagé de gestion de quarantaine (facteur commun des 4 couches).

Ce module fournit les briques réutilisables pour l'isolation non bloquante
d'enregistrements invalides ou corrompus, utilisée par :

- `src/ingestion/quarantine.py`  (fichiers sources corrompus)
- `src/cleaning/quarantine.py`    (lignes Silver non résolvables)
- `src/canonical_model/quarantine.py` (rejets de validation Pydantic canonique)
- `src/validation/quarantine.py` (rejets de validation FHIR R4)

Chaque couche conserve ses propres codes d'erreur et schémas Parquet
spécifiques, tout en s'appuyant sur ce socle pour :

- l'enregistrement d'incidents avec métadonnées communes (fichier, ligne,
  type d'entité, code d'erreur, message, données brutes, horodatage) ;
- la persistance en Apache Parquet + miroir JSONL ;
- la lecture des enregistrements archivés ;
- la conversion en DataFrame pandas.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

# ==============================================================================
# TAXONOMIE DES CODES D'ERREUR COMMUNS
# ==============================================================================


class QuarantineErrorCode(StrEnum):
    """Codes d'erreur standards applicables à toutes les couches de quarantaine."""

    ERR_CORRUPT_RECORD = "ERR_CORRUPT_RECORD"
    ERR_MISSING_PRIMARY_KEY = "ERR_MISSING_PRIMARY_KEY"
    ERR_SCHEMA_VIOLATION = "ERR_SCHEMA_VIOLATION"
    ERR_UNKNOWN = "ERR_UNKNOWN"
    ERR_VALIDATION_FAILED = "ERR_VALIDATION_FAILED"
    ERR_INVALID_REFERENCE = "ERR_INVALID_REFERENCE"


# ==============================================================================
# MODÈLE PYDANTIC V2 DE BASE POUR UN ENREGISTREMENT DE QUARANTAINE
# ==============================================================================


class QuarantineRecord(BaseModel):
    """Enregistrement unitaire d'un incident de quarantaine.

    Champs communs à toutes les couches. Chaque couche peut étendre ce modèle
    avec ses propres champs spécifiques (ex. ``bundle_file``, ``profile_url``,
    ``table_name``, ``resource_type``...) via l'héritage Pydantic.
    """

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        validate_assignment=True,
    )

    quarantine_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        min_length=1,
        description="Identifiant unique UUIDv4 de l'enregistrement de quarantaine",
    )
    source_file: str = Field(
        ...,
        min_length=1,
        description="Fichier ou source de données d'origine",
    )
    source_row: int | None = Field(
        default=None,
        ge=0,
        description="Indice de la ligne ou entrée source rejetée (None si inconnu)",
    )
    entity_type: str = Field(
        ...,
        min_length=1,
        description="Type de l'entité mise en quarantaine (ex. Patient, Bundle, Condition)",
    )
    reason_code: str = Field(
        ...,
        min_length=1,
        description="Code normalisé du motif d'exclusion",
    )
    error_message: str = Field(
        default="",
        description="Description détaillée de l'anomalie",
    )
    raw_data: str = Field(
        default="{}",
        description="Contenu source brut au format JSON pour reproductibilité et audit",
    )
    quarantined_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="Horodatage ISO 8601 UTC de détection de l'incident",
    )

    @field_validator("quarantined_at", mode="before")
    @classmethod
    def _parse_quarantined_at(cls, val: Any) -> datetime:
        """Parse et normalise les horodatages en objets datetime timezone-aware UTC."""
        if val is None:
            return datetime.now(UTC)
        if isinstance(val, str):
            v_clean = val.replace("Z", "+00:00")
            dt = datetime.fromisoformat(v_clean)
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        if isinstance(val, datetime):
            return val.replace(tzinfo=UTC) if val.tzinfo is None else val.astimezone(UTC)
        raise ValueError(f"Horodatage invalide pour quarantined_at : {val}")

    @field_validator("raw_data", mode="before")
    @classmethod
    def _ensure_raw_data_str(cls, val: Any) -> str:
        """Normalise et préserve les caractères spéciaux UTF-8 et dictionnaires en JSON."""
        if val is None:
            return "{}"
        if isinstance(val, (dict, list)):
            try:
                return json.dumps(val, ensure_ascii=False, default=str)
            except Exception as dump_err:
                return json.dumps({"unserializable_raw_data": str(dump_err)}, ensure_ascii=False)
        if isinstance(val, str):
            if val == "":
                return "{}"
            try:
                parsed = json.loads(val)
                return json.dumps(parsed, ensure_ascii=False)
            except Exception:
                return json.dumps({"raw_content": val}, ensure_ascii=False)
        try:
            return json.dumps({"raw_content": str(val)}, ensure_ascii=False)
        except Exception:
            return '{"unserializable_raw_data": true}'

    def to_dict(self) -> dict[str, Any]:
        """Convertit l'enregistrement en dictionnaire plat."""
        return {
            "quarantine_id": self.quarantine_id,
            "source_file": self.source_file,
            "source_row": self.source_row,
            "entity_type": self.entity_type,
            "reason_code": self.reason_code,
            "error_message": self.error_message,
            "raw_data": self.raw_data,
            "quarantined_at": self.quarantined_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


# ==============================================================================
# SCHÉMA PYARROW PARQUET DE BASE (extensible par chaque couche)
# ==============================================================================

COMMON_QUARANTINE_SCHEMA: pa.Schema = pa.schema(
    [
        pa.field("quarantine_id", pa.string(), nullable=False),
        pa.field("source_file", pa.string(), nullable=False),
        pa.field("source_row", pa.int64(), nullable=True),
        pa.field("entity_type", pa.string(), nullable=False),
        pa.field("reason_code", pa.string(), nullable=False),
        pa.field("error_message", pa.string(), nullable=False),
        pa.field("raw_data", pa.string(), nullable=False),
        pa.field("quarantined_at", pa.string(), nullable=False),
    ]
)

COMMON_QUARANTINE_ARROW_SCHEMA: pa.Schema = COMMON_QUARANTINE_SCHEMA


# ==============================================================================
# GESTIONNAIRE DE QUARANTAINE GÉNÉRIQUE
# ==============================================================================


class QuarantineManager:
    """Collecteur et gestionnaire de persistance des enregistrements de quarantaine.

    Fournit :

    - ``record()`` : ajoute un incident en mémoire (non bloquant)
    - ``save()`` : persiste en Apache Parquet (SNAPPY) + miroir JSONL
    - ``load_records()`` : recharge les enregistrements archivés depuis un répertoire
    - ``to_dataframe()`` : convertit le registre en DataFrame pandas
    """

    def __init__(
        self,
        default_path: Path | str = Path("data/quarantine/quarantine.parquet"),
        quarantine_dir: Path | str | None = None,
        schema: pa.Schema = COMMON_QUARANTINE_SCHEMA,
    ) -> None:
        if quarantine_dir is not None:
            q_dir = Path(quarantine_dir)
            if q_dir.suffix == ".parquet":
                self.default_path = q_dir
            else:
                self.default_path = q_dir / "quarantine.parquet"
        else:
            self.default_path = Path(default_path)
        self.schema = schema
        self._records: list[QuarantineRecord] = []

    def get_records(self) -> list[QuarantineRecord]:
        """Retourne la liste des enregistrements de quarantaine accumulés."""
        return list(self._records)

    @property
    def records(self) -> list[QuarantineRecord]:
        """Alias de propriété pour get_records."""
        return list(self._records)

    @property
    def quarantined_count(self) -> int:
        """Décompte des enregistrements en quarantaine."""
        return len(self._records)

    def __len__(self) -> int:
        return len(self._records)

    def clear(self) -> None:
        """Réinitialise le registre en mémoire."""
        self._records.clear()

    def record(
        self,
        source_file: str,
        entity_type: str,
        reason_code: str,
        error_message: str = "",
        source_row: int | None = None,
        raw_data: str | dict[str, Any] = "{}",
        quarantined_at: datetime | str | None = None,
        quarantine_id: str | None = None,
    ) -> QuarantineRecord:
        """Enregistre un incident d'exclusion de façon non bloquante.

        Args:
            source_file: Fichier ou source d'origine.
            entity_type: Type de l'entité (ex. Patient, Bundle).
            reason_code: Code normalisé du motif d'exclusion.
            error_message: Message détaillé de l'anomalie.
            source_row: Indice de la ligne/entrée source (None si inconnu).
            raw_data: Données brutes (dict, list ou str JSON).
            quarantined_at: Horodatage optionnel (défaut : maintenant UTC).
            quarantine_id: ID optionnel (défaut : UUIDv4 généré).

        Returns:
            L'enregistrement de quarantaine créé.
        """
        try:
            record = QuarantineRecord(
                quarantine_id=quarantine_id or str(uuid.uuid4()),
                source_file=source_file,
                source_row=source_row,
                entity_type=entity_type,
                reason_code=reason_code,
                error_message=error_message,
                raw_data=raw_data,
                quarantined_at=quarantined_at,
            )
        except Exception as exc:
            logger.warning("QuarantineRecord validation failed, using fallback: %s", exc)
            record = QuarantineRecord(
                quarantine_id=quarantine_id or str(uuid.uuid4()),
                source_file=str(source_file) if source_file else "unknown",
                source_row=source_row
                if isinstance(source_row, int)
                and not isinstance(source_row, bool)
                and source_row >= 0
                else None,
                entity_type=str(entity_type) if entity_type else "UnknownEntity",
                reason_code=str(reason_code) if reason_code else QuarantineErrorCode.ERR_UNKNOWN,
                error_message=str(error_message) if error_message else "",
                raw_data=str(raw_data) if raw_data is not None else "{}",
                quarantined_at=quarantined_at,
            )

        self._records.append(record)
        logger.debug(
            "Incident consigné en quarantaine : entity=%s, code=%s, file=%s, row=%s",
            record.entity_type,
            record.reason_code,
            record.source_file,
            record.source_row,
        )
        return record

    def to_dataframe(self) -> Any:
        """Convertit le registre en DataFrame pandas selon le schéma commun."""
        import pandas as pd

        if not self._records:
            return pd.DataFrame(
                columns=[
                    "quarantine_id",
                    "source_file",
                    "source_row",
                    "entity_type",
                    "reason_code",
                    "error_message",
                    "raw_data",
                    "quarantined_at",
                ]
            ).astype({"source_row": "int64"})

        rows = [r.to_dict() for r in self._records]
        df = pd.DataFrame(rows)
        if "source_row" in df.columns:
            df["source_row"] = df["source_row"].astype("int64")
        return df

    def save(
        self,
        path: Path | str | None = None,
        parquet_filename: str = "quarantine.parquet",
        jsonl_filename: str = "quarantine.jsonl",
    ) -> tuple[Path, Path]:
        """Sauvegarde les enregistrements isolés en Parquet + miroir JSONL.

        Args:
            path: Chemin cible (fichier .parquet ou répertoire).
            parquet_filename: Nom du fichier Parquet si ``path`` est un répertoire.
            jsonl_filename: Nom du fichier JSONL miroir.

        Returns:
            Tuple ``(chemin_parquet, chemin_jsonl)``.
        """
        target = Path(path) if path is not None else self.default_path
        if target.suffix == ".parquet":
            parquet_path = target
            parquet_path.parent.mkdir(parents=True, exist_ok=True)
            jsonl_path = parquet_path.with_suffix(".jsonl")
        else:
            target.mkdir(parents=True, exist_ok=True)
            parquet_path = target / parquet_filename
            jsonl_path = target / jsonl_filename

        rows = [r.to_dict() for r in self._records]
        table = pa.Table.from_pylist(rows, schema=self.schema)

        pq.write_table(
            table,
            parquet_path,
            compression="SNAPPY",
        )

        # Miroir JSONL pour inspection textuelle et audit
        with open(jsonl_path, "w", encoding="utf-8") as f:
            for r in self._records:
                f.write(r.model_dump_json() + "\n")

        logger.info(
            "Quarantaine persistée : %s (%d enregistrements), miroir JSONL : %s",
            parquet_path,
            len(self._records),
            jsonl_path,
        )
        return parquet_path, jsonl_path

    @classmethod
    def load_records(
        cls,
        quarantine_dir: Path | str,
        record_model: type[QuarantineRecord] = QuarantineRecord,
    ) -> list[QuarantineRecord]:
        """Charge l'ensemble des fiches d'incident archivées dans un répertoire.

        Args:
            quarantine_dir: Répertoire contenant les fichiers .quarantine.json
                ou un miroir .jsonl.
            record_model: Modèle Pydantic à utiliser pour la validation.

        Returns:
            Liste des enregistrements chargés.
        """
        qdir = Path(quarantine_dir)
        if not qdir.exists():
            return []

        records: list[QuarantineRecord] = []
        for json_path in sorted(qdir.glob("*.json")):
            try:
                rec = record_model.model_validate_json(json_path.read_text(encoding="utf-8"))
                records.append(rec)
            except Exception:
                continue

        return records


# Alias d'interopérabilité
QuarantineEngine = QuarantineManager
