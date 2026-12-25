"""Transformateur pour les actes vaccinaux (Immunization / Vaccination) et réparation déterministe des sentinelles."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from src.canonical_model.immunization import CanonicalImmunization
from src.canonical_model.transformers.base import BaseTransformer
from src.cleaning.rules.sentinels import is_sentinel

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager

logger = logging.getLogger(__name__)

SENTINEL_SET: frozenset[str] = frozenset(
    {
        "-1",
        "999",
        "-999",
        "9999",
        "NA",
        "ND",
        "N/A",
        "N / A",
        "N.A.",
        "N.D.",
        "INCONNU",
        "?",
        "NULL",
        "NONE",
        "UNKNOWN",
        "MISSING",
    }
)


def _is_sentinel_facility(val: Any) -> bool:
    """Détecte si la valeur de structure est une sentinelle invalide."""
    if val is None:
        return True
    s = str(val).strip()
    if not s or s.upper() in SENTINEL_SET:
        return True
    try:
        if is_sentinel(val):
            return True
    except Exception:
        pass
    return len(s) < 10


class ImmunizationTransformer(BaseTransformer[CanonicalImmunization]):
    """Transformateur des actes vaccinaux Silver vers CanonicalImmunization avec réparation des 28 sentinelles."""

    entity_type = "immunization"
    model_cls = CanonicalImmunization

    def __init__(
        self,
        encounters_map: dict[str, Any] | None = None,
        quarantine_manager: QuarantineManager | None = None,
        mpi_map: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(quarantine_manager=quarantine_manager, **kwargs)
        self.encounters_map = encounters_map or {}
        self.mpi_map = mpi_map or {}

    def _prepare_row(self, row: dict[str, Any], **context: Any) -> dict[str, Any]:
        d = dict(row)
        d = self._ensure_traceability(
            d, default_file="immunizations.parquet", id_field="immunization_id"
        )

        enc_map = (
            context.get("encounters_map")
            if context.get("encounters_map") is not None
            else self.encounters_map
        )
        resolved_mpi = (
            context.get("mpi_map") if context.get("mpi_map") is not None else self.mpi_map
        )

        fac_id = d.get("facility_id")
        if _is_sentinel_facility(fac_id):
            enc_id = d.get("encounter_id")
            resolved_fac = None
            if enc_id and enc_map and enc_id in enc_map:
                enc_data = enc_map[enc_id]
                if isinstance(enc_data, dict):
                    resolved_fac = enc_data.get("facility_id")
                elif isinstance(enc_data, str):
                    resolved_fac = enc_data

            if resolved_fac and not _is_sentinel_facility(resolved_fac):
                d["facility_id"] = str(resolved_fac)
            else:
                raise ValueError(
                    f"Sentinel facility_id '{fac_id}' could not be resolved from parent encounter '{enc_id}'"
                )

        pat_id = d.get("patient_id")
        if not d.get("mpi_id") and pat_id and resolved_mpi and pat_id in resolved_mpi:
            d["mpi_id"] = resolved_mpi[pat_id]

        return d

    def transform_safe(
        self,
        row: dict[str, Any] | Any,
        quarantine: QuarantineManager | None = None,
        encounters_map: dict[str, Any] | None = None,
        mpi_map: dict[str, str] | None = None,
        **context: Any,
    ) -> CanonicalImmunization | None:
        ctx = dict(context)
        if encounters_map is not None:
            ctx["encounters_map"] = encounters_map
        if mpi_map is not None:
            ctx["mpi_map"] = mpi_map
        return super().transform_safe(row, quarantine=quarantine, **ctx)
