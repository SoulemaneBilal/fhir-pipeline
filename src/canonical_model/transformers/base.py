"""Socle générique unifié pour les transformateurs Silver vers Modèle Canonique (Étape 9)."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar

import pandas as pd
import pyarrow as pa
from pydantic import ValidationError

from src.canonical_model.base import CanonicalBaseModel
from src.canonical_model.quarantine import (
    VAL_ERR_CLINICAL_CONSISTENCY,
    VAL_ERR_EXTRA_FIELD,
    VAL_ERR_MISSING_KEY,
    VAL_ERR_PYDANTIC,
    VAL_ERR_RANGE,
    VAL_ERR_SENTINEL_UNRESOLVED,
    QuarantineManager,
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=CanonicalBaseModel)


@dataclass
class TransformationResult(Generic[T]):
    """Résultat d'une transformation par lot avec double accès objet et tuple."""

    accepted: list[T] = field(default_factory=list)
    quarantined: int = 0

    def __iter__(self):
        return iter((self.accepted, self.quarantined))

    def __getitem__(self, idx: int) -> Any:
        return (self.accepted, self.quarantined)[idx]

    def __len__(self) -> int:
        return 2


class BaseTransformer(Generic[T]):
    """Transformateur de base abstrait gérant la normalisation, la validation et la quarantaine."""

    entity_type: str = "base"
    model_cls: type[T] = CanonicalBaseModel  # type: ignore

    def __init__(
        self,
        quarantine_manager: QuarantineManager | None = None,
        **kwargs: Any,
    ) -> None:
        self.quarantine_manager = quarantine_manager
        self.config = kwargs

    def __call__(self, row: dict[str, Any] | Any, **context: Any) -> T:
        """Permet l'invocation directe transformer(row, **context)."""
        return self.transform(row, **context)

    def _clean_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        """Nettoie les valeurs sentinelles Parquet/Pandas (NaN, pd.NA, NAType)."""
        cleaned: dict[str, Any] = {}
        for k, v in data.items():
            if (
                v is None
                or isinstance(v, float)
                and math.isnan(v)
                or hasattr(v, "__class__")
                and v.__class__.__name__ in ("NAType", "NaTType")
                or pd.isna(v)
                and not isinstance(v, (str, list, dict))
            ):
                cleaned[k] = None
            else:
                cleaned[k] = v
        return cleaned

    def _ensure_traceability(
        self,
        data: dict[str, Any],
        default_file: str,
        id_field: str,
        row_idx: int | None = None,
    ) -> dict[str, Any]:
        """Garantit l'exhaustivité des métadonnées de traçabilité requises par CanonicalBaseModel."""
        if (
            "source_id" not in data
            or data["source_id"] is None
            or str(data["source_id"]).strip() == ""
        ):
            source_val = data.get(id_field)
            data["source_id"] = str(source_val) if source_val is not None else ""

        if "source_file" not in data or not data["source_file"]:
            data["source_file"] = default_file

        if "source_row" not in data or data["source_row"] is None:
            data["source_row"] = row_idx if row_idx is not None else 0

        if "content_hash" not in data or not data["content_hash"]:
            sorted_keys = sorted(data.keys())
            summary = {k: str(data[k]) for k in sorted_keys if k != "content_hash"}
            raw_bytes = json.dumps(summary, sort_keys=True, default=str).encode("utf-8")
            data["content_hash"] = hashlib.sha256(raw_bytes).hexdigest()

        if "ingested_at" not in data or data["ingested_at"] is None:
            data["ingested_at"] = datetime.now(UTC)

        return data

    def _prepare_row(self, row: dict[str, Any], **_context: Any) -> dict[str, Any]:
        """Méthode hook de préparation spécifique par entité (à surcharger par les sous-classes)."""
        return row

    def transform(self, row: dict[str, Any] | Any, **context: Any) -> T:
        """Transforme un enregistrement unitaire et retourne l'instance validée ou lève une exception."""
        raw_data = row.to_dict() if hasattr(row, "to_dict") else dict(row)

        cleaned = self._clean_dict(raw_data)
        prepared = self._prepare_row(cleaned, **context)
        return self.model_cls.model_validate(prepared)

    def transform_safe(
        self,
        row: dict[str, Any] | Any,
        quarantine: QuarantineManager | None = None,
        **context: Any,
    ) -> T | None:
        """Tente la transformation ; en cas d'erreur, consigne en quarantaine et retourne None."""
        qm = quarantine if quarantine is not None else self.quarantine_manager
        try:
            return self.transform(row, **context)
        except Exception as exc:
            raw_dict = row.to_dict() if hasattr(row, "to_dict") else dict(row)

            error_msg = str(exc)
            error_code = VAL_ERR_PYDANTIC

            if isinstance(exc, ValidationError):
                for err in exc.errors():
                    err_type = str(err.get("type", ""))
                    if "missing" in err_type:
                        error_code = VAL_ERR_MISSING_KEY
                        break
                    if "extra" in err_type:
                        error_code = VAL_ERR_EXTRA_FIELD
                        break
                    if "range" in err_type or "greater" in err_type or "less" in err_type:
                        error_code = VAL_ERR_RANGE
                        break
                    if "inv-02" in str(err.get("msg", "")).lower():
                        error_code = VAL_ERR_CLINICAL_CONSISTENCY
                        break
            elif "inv-02" in error_msg.lower() or "male" in error_msg.lower():
                error_code = VAL_ERR_CLINICAL_CONSISTENCY
            elif "sentinel" in error_msg.lower():
                error_code = VAL_ERR_SENTINEL_UNRESOLVED
            elif isinstance(exc, KeyError):
                error_code = VAL_ERR_MISSING_KEY

            source_file = str(raw_dict.get("source_file", f"{self.entity_type}.parquet"))
            source_row = raw_dict.get("source_row")
            source_id = str(
                raw_dict.get(
                    "source_id",
                    raw_dict.get(
                        f"{self.entity_type}_id",
                        raw_dict.get("patient_id", raw_dict.get("facility_id", "")),
                    ),
                )
                or ""
            )

            if qm is not None:
                qm.record_failure(
                    entity_type=self.entity_type,
                    source_file=source_file,
                    source_row=source_row if isinstance(source_row, int) else None,
                    source_id=source_id or None,
                    error_code=error_code,
                    error_message=error_msg,
                    raw_data=raw_dict,
                )
            else:
                logger.warning(
                    "Rejet sans QuarantineManager : entity=%s, id=%s, err=%s",
                    self.entity_type,
                    source_id,
                    error_msg,
                )
            return None

    def transform_table(
        self,
        table: pa.Table | pd.DataFrame,
        quarantine: QuarantineManager | None = None,
        **context: Any,
    ) -> TransformationResult[T]:
        """Transforme un lot complet d'enregistrements Parquet/Pandas."""
        df = table.to_pandas() if isinstance(table, pa.Table) else table

        accepted: list[T] = []
        quarantined_count = 0
        qm = quarantine if quarantine is not None else self.quarantine_manager

        for idx, row in df.iterrows():
            row_dict = row.to_dict()
            if "source_row" not in row_dict or row_dict["source_row"] is None:
                row_dict["source_row"] = idx
            instance = self.transform_safe(row_dict, quarantine=qm, **context)
            if instance is not None:
                accepted.append(instance)
            else:
                quarantined_count += 1

        return TransformationResult(accepted=accepted, quarantined=quarantined_count)
