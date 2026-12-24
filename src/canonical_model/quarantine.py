"""Moteur de quarantaine canonique et taxonomie des motifs de rejet (Étape 9).

Conforme aux spécifications techniques Étape 9 et au Principe #6 (Invariant INV-06) :
- Isolation non bloquante des lignes non résolvables ou non conformes aux profils canoniques.
- Conservation inviolable des données sources brutes au format JSON UTF-8.
- Taxonomie standardisée des codes d'erreur (VAL_ERR_*).
- Persistance Apache Parquet stricte (CANONICAL_QUARANTINE_SCHEMA) et miroir JSONL.

S'appuie sur le socle partagé :mod:`src.common.quarantine` pour l'enregistrement
générique d'incidents et la persistance Parquet/JSONL.
"""

from __future__ import annotations

import contextlib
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

from src.common.quarantine import QuarantineManager as _CommonQuarantineManager

logger = logging.getLogger(__name__)

# ==============================================================================
# TAXONOMIE DES CODES D'ERREUR STANDARDISÉS (VAL_ERR_*)
# ==============================================================================


class QuarantineErrorCode(StrEnum):
    """Codes standardisés des anomalies de validation et de pivot canonique."""

    VAL_ERR_PYDANTIC = "VAL_ERR_PYDANTIC"
    VAL_ERR_MISSING_KEY = "VAL_ERR_MISSING_KEY"
    VAL_ERR_EXTRA_FIELD = "VAL_ERR_EXTRA_FIELD"
    VAL_ERR_INVALID_CODE = "VAL_ERR_INVALID_CODE"
    VAL_ERR_TYPE_COERCION = "VAL_ERR_TYPE_COERCION"
    VAL_ERR_RANGE = "VAL_ERR_RANGE"
    VAL_ERR_CLINICAL_CONSISTENCY = "VAL_ERR_CLINICAL_CONSISTENCY"
    VAL_ERR_GEOGRAPHY = "VAL_ERR_GEOGRAPHY"
    VAL_ERR_SENTINEL_UNRESOLVED = "VAL_ERR_SENTINEL_UNRESOLVED"
    VAL_ERR_INTEGRITY = "VAL_ERR_INTEGRITY"
    VAL_ERR_INVALID_REFERENCE = "VAL_ERR_INVALID_REFERENCE"


# Alias d'interopérabilité pour l'énumération
CanonicalErrorCode = QuarantineErrorCode

# Constantes globales de taxonomie pour imports directs
VAL_ERR_PYDANTIC: str = QuarantineErrorCode.VAL_ERR_PYDANTIC.value
VAL_ERR_MISSING_KEY: str = QuarantineErrorCode.VAL_ERR_MISSING_KEY.value
VAL_ERR_EXTRA_FIELD: str = QuarantineErrorCode.VAL_ERR_EXTRA_FIELD.value
VAL_ERR_INVALID_CODE: str = QuarantineErrorCode.VAL_ERR_INVALID_CODE.value
VAL_ERR_TYPE_COERCION: str = QuarantineErrorCode.VAL_ERR_TYPE_COERCION.value
VAL_ERR_RANGE: str = QuarantineErrorCode.VAL_ERR_RANGE.value
VAL_ERR_CLINICAL_CONSISTENCY: str = QuarantineErrorCode.VAL_ERR_CLINICAL_CONSISTENCY.value
VAL_ERR_GEOGRAPHY: str = QuarantineErrorCode.VAL_ERR_GEOGRAPHY.value
VAL_ERR_SENTINEL_UNRESOLVED: str = QuarantineErrorCode.VAL_ERR_SENTINEL_UNRESOLVED.value
VAL_ERR_INTEGRITY: str = QuarantineErrorCode.VAL_ERR_INTEGRITY.value
VAL_ERR_INVALID_REFERENCE: str = QuarantineErrorCode.VAL_ERR_INVALID_REFERENCE.value

# Aliases de compatibilité ascendante
ERR_PYDANTIC_VALIDATION: str = VAL_ERR_PYDANTIC
ERR_MISSING_FIELD: str = VAL_ERR_MISSING_KEY
ERR_INVALID_REFERENCE: str = VAL_ERR_INVALID_CODE

VALID_ERROR_CODES: frozenset[str] = frozenset(
    [
        VAL_ERR_PYDANTIC,
        VAL_ERR_MISSING_KEY,
        VAL_ERR_EXTRA_FIELD,
        VAL_ERR_INVALID_CODE,
        VAL_ERR_TYPE_COERCION,
        VAL_ERR_RANGE,
        VAL_ERR_CLINICAL_CONSISTENCY,
        VAL_ERR_GEOGRAPHY,
        VAL_ERR_SENTINEL_UNRESOLVED,
        VAL_ERR_INTEGRITY,
        VAL_ERR_INVALID_REFERENCE,
        ERR_PYDANTIC_VALIDATION,
        ERR_MISSING_FIELD,
        ERR_INVALID_REFERENCE,
    ]
)


# ==============================================================================
# SCHÉMA PYARROW PARQUET DU REGISTRE DE QUARANTAINE CANONIQUE
# ==============================================================================

CANONICAL_QUARANTINE_SCHEMA: pa.Schema = pa.schema(
    [
        pa.field("quarantine_id", pa.string(), nullable=False),
        pa.field("source_file", pa.string(), nullable=False),
        pa.field("source_row", pa.int64(), nullable=True),
        pa.field("source_id", pa.string(), nullable=True),
        pa.field("entity_type", pa.string(), nullable=False),
        pa.field("error_code", pa.string(), nullable=False),
        pa.field("error_message", pa.string(), nullable=False),
        pa.field("raw_data", pa.string(), nullable=False),
        pa.field("quarantined_at", pa.string(), nullable=False),
    ]
)

# Alias de commodité pour le schéma Arrow
CANONICAL_QUARANTINE_ARROW_SCHEMA: pa.Schema = CANONICAL_QUARANTINE_SCHEMA


# ==============================================================================
# MODÈLE PYDANTIC V2 DU REGISTRE DE QUARANTAINE CANONIQUE
# ==============================================================================


class QuarantineRecord(BaseModel):
    """Enregistrement unitaire d'un incident de validation ou de transformation canonique.

    Conserve l'intégralité du contexte source et de la trace d'erreur sans interrompre le pipeline.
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
        description="Fichier Parquet ou source de données d'origine",
    )
    source_row: int | None = Field(
        default=None,
        ge=0,
        description="Indice de la ligne source rejetée (None si inconnu)",
    )
    source_id: str | None = Field(
        default=None,
        description="Identifiant unique primaire dans le système source (None si absent)",
    )
    entity_type: str = Field(
        ...,
        min_length=1,
        description="Type de l'entité canonique visée (ex: Patient, Diagnostic, Grossesse)",
    )
    error_code: str = Field(
        ...,
        min_length=1,
        description="Code normalisé du motif d'exclusion (ex: VAL_ERR_PYDANTIC)",
    )
    error_message: str = Field(
        default="",
        description="Description détaillée de l'anomalie ou trace de validation Pydantic",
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

    def to_parquet_dict(self) -> dict[str, Any]:
        """Convertit l'enregistrement en dictionnaire conforme à CANONICAL_QUARANTINE_SCHEMA."""
        return {
            "quarantine_id": self.quarantine_id,
            "source_file": self.source_file,
            "source_row": self.source_row,
            "source_id": self.source_id,
            "entity_type": self.entity_type,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "raw_data": self.raw_data,
            "quarantined_at": self.quarantined_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


# ==============================================================================
# GESTIONNAIRE DE QUARANTAINE CANONIQUE (INV-06)
# ==============================================================================


class QuarantineManager:
    """Collecteur et gestionnaire de persistance des enregistrements en quarantaine.

    Délègue l'enregistrement générique d'incidents et la persistance Parquet/JSONL
    au socle partagé :class:`src.common.quarantine.QuarantineManager`, tout en
    conservant l'API spécifique à la couche canonique (``record_failure``,
    schéma ``CANONICAL_QUARANTINE_SCHEMA``, champ ``source_id``).
    """

    def __init__(
        self,
        default_path: Path | str = Path("data/quarantine/canonical_quarantine.parquet"),
        quarantine_dir: Path | str | None = None,
    ) -> None:
        if quarantine_dir is not None:
            q_dir = Path(quarantine_dir)
            if q_dir.suffix == ".parquet":
                self.default_path = q_dir
            else:
                self.default_path = q_dir / "canonical_quarantine.parquet"
        else:
            self.default_path = Path(default_path)
        self._records: list[QuarantineRecord] = []
        # Socle partagé pour la persistance générique
        self._common_mgr = _CommonQuarantineManager(default_path=self.default_path)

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

    def record_failure(
        self,
        entity_type: str,
        source_file: str,
        source_row: int | None = None,
        source_id: str | None = None,
        error_code: str = VAL_ERR_PYDANTIC,
        error_message: str = "",
        raw_data: str | dict[str, Any] = "{}",
        quarantined_at: datetime | str | None = None,
        quarantine_id: str | None = None,
    ) -> QuarantineRecord:
        """Enregistre un incident d'exclusion de façon non bloquante (Invariant INV-06)."""
        kwargs: dict[str, Any] = {
            "entity_type": entity_type,
            "source_file": source_file,
            "source_row": source_row,
            "source_id": source_id,
            "error_code": error_code,
            "error_message": error_message,
            "raw_data": raw_data,
        }
        if quarantined_at is not None:
            kwargs["quarantined_at"] = quarantined_at
        if quarantine_id is not None:
            kwargs["quarantine_id"] = quarantine_id

        try:
            record = QuarantineRecord(**kwargs)
        except Exception as exc:
            logger.warning(
                "QuarantineRecord validation failed in fail-safe fallback: %s. Using relaxed values.",
                exc,
            )
            clean_raw: str
            if isinstance(raw_data, (dict, list)):
                try:
                    clean_raw = json.dumps(raw_data, ensure_ascii=False, default=str)
                except Exception as raw_exc:
                    clean_raw = json.dumps(
                        {"unserializable_raw_data": str(raw_exc)}, ensure_ascii=False
                    )
            elif isinstance(raw_data, str):
                clean_raw = raw_data if raw_data else "{}"
            elif raw_data is None:
                clean_raw = "{}"
            else:
                try:
                    clean_raw = str(raw_data)
                except Exception:
                    clean_raw = "{}"

            clean_source_row = (
                source_row
                if (
                    isinstance(source_row, int)
                    and not isinstance(source_row, bool)
                    and source_row >= 0
                )
                else None
            )

            clean_qid: str
            if isinstance(quarantine_id, str) and quarantine_id.strip():
                clean_qid = quarantine_id.strip()
            elif quarantine_id is not None and not isinstance(quarantine_id, bool):
                try:
                    s = str(quarantine_id).strip()
                    clean_qid = s if s else str(uuid.uuid4())
                except Exception:
                    clean_qid = str(uuid.uuid4())
            else:
                clean_qid = str(uuid.uuid4())

            try:
                clean_source_file = str(source_file).strip() if source_file is not None else ""
            except Exception:
                clean_source_file = ""
            clean_source_file = clean_source_file or "unknown"

            try:
                clean_source_id = (
                    str(source_id).strip()
                    if (source_id is not None and not isinstance(source_id, bool))
                    else None
                )
            except Exception:
                clean_source_id = None

            try:
                clean_entity_type = str(entity_type).strip() if entity_type is not None else ""
            except Exception:
                clean_entity_type = ""
            clean_entity_type = clean_entity_type or "UnknownEntity"

            try:
                clean_error_code = str(error_code).strip() if error_code is not None else ""
            except Exception:
                clean_error_code = ""
            clean_error_code = clean_error_code or VAL_ERR_PYDANTIC

            try:
                clean_msg = str(error_message) if error_message is not None else ""
            except Exception:
                clean_msg = ""
            clean_error_message = (
                f"{clean_msg} (Fallback error: {exc})" if clean_msg else f"Fallback error: {exc}"
            )

            try:
                record = QuarantineRecord(
                    quarantine_id=clean_qid,
                    source_file=clean_source_file,
                    source_row=clean_source_row,
                    source_id=clean_source_id,
                    entity_type=clean_entity_type,
                    error_code=clean_error_code,
                    error_message=clean_error_message,
                    raw_data=clean_raw,
                )
            except Exception as catastrophic_exc:
                logger.critical(
                    "Catastrophic failure in record_failure fallback: %s. Using hardcoded emergency record.",
                    catastrophic_exc,
                )
                record = QuarantineRecord(
                    quarantine_id=str(uuid.uuid4()),
                    source_file="unknown",
                    source_row=None,
                    source_id=None,
                    entity_type="UnknownEntity",
                    error_code=VAL_ERR_PYDANTIC,
                    error_message=f"Catastrophic quarantine failure: {catastrophic_exc}",
                    raw_data="{}",
                )

        self._records.append(record)

        # Enregistrement également dans le socle commun (socle partagé)
        with contextlib.suppress(Exception):
            self._common_mgr.record(
                source_file=source_file,
                entity_type=entity_type,
                reason_code=str(error_code),
                error_message=error_message,
                source_row=source_row,
                raw_data={
                    "source_id": source_id,
                    "raw_data": raw_data,
                    "quarantine_id": quarantine_id,
                },
                quarantined_at=quarantined_at,
                quarantine_id=quarantine_id,
            )

        logger.debug(
            "Incident consigné en quarantaine : entity=%s, code=%s, file=%s, row=%s",
            record.entity_type,
            record.error_code,
            record.source_file,
            record.source_row,
        )
        return record

    def save(
        self,
        path: Path | str | None = None,
    ) -> int:
        """Sauvegarde les enregistrements isolés en format Apache Parquet et miroir JSONL.

        Crée automatiquement les dossiers parents inexistants.
        Génère un fichier valide à 0 ligne si aucun incident n'est enregistré.
        Retourne le nombre d'enregistrements persistés.
        """
        target = Path(path) if path is not None else self.default_path
        if target.suffix == ".parquet":
            target_file = target
            target_file.parent.mkdir(parents=True, exist_ok=True)
        else:
            target.mkdir(parents=True, exist_ok=True)
            target_file = target / "canonical_quarantine.parquet"

        rows = [r.to_parquet_dict() for r in self._records]
        table = pa.Table.from_pylist(rows, schema=CANONICAL_QUARANTINE_SCHEMA)

        pq.write_table(
            table,
            target_file,
            compression="SNAPPY",
        )

        # Miroir JSONL pour inspection textuelle et audit
        jsonl_file = target_file.with_suffix(".jsonl")
        with open(jsonl_file, "w", encoding="utf-8") as f:
            for r in self._records:
                f.write(r.model_dump_json() + "\n")

        # Sauvegarde également dans le socle commun (miroir partagé)
        try:
            common_dir = Path("data/quarantine")
            common_dir.mkdir(parents=True, exist_ok=True)
            self._common_mgr.save(path=common_dir / "canonical_quarantine.parquet")
        except Exception:
            # Le socle commun ne doit jamais bloquer la couche canonique
            pass

        logger.info(
            "Quarantaine canonique persistée : %s (%d enregistrements)",
            target_file,
            len(self._records),
        )
        return len(self._records)


# Aliases d'interopérabilité
CanonicalQuarantineManager = QuarantineManager
QuarantineEngine = QuarantineManager
