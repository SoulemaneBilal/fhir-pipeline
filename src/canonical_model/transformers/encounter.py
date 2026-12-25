"""Transformateur Silver vers CanonicalEncounter (Consultations)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.canonical_model.encounter import CanonicalEncounter
from src.canonical_model.transformers.base import BaseTransformer

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager


class EncounterTransformer(BaseTransformer[CanonicalEncounter]):
    """Transformateur de consultations médicales avec résolution MPI et chronologie."""

    entity_type = "encounter"
    model_cls = CanonicalEncounter

    def __init__(
        self,
        quarantine_manager: QuarantineManager | None = None,
        mpi_map: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(quarantine_manager=quarantine_manager, **kwargs)
        self.mpi_map = mpi_map or {}

    def _prepare_row(self, row: dict[str, Any], **context: Any) -> dict[str, Any]:
        d = dict(row)
        d = self._ensure_traceability(d, default_file="encounters.parquet", id_field="encounter_id")

        # Résolution optionnelle mpi_id
        mpi_map = context.get("mpi_map") or self.mpi_map
        if ("mpi_id" not in d or not d["mpi_id"]) and mpi_map:
            pat_id = d.get("patient_id")
            if pat_id and pat_id in mpi_map:
                d["mpi_id"] = mpi_map[pat_id]

        # Nettoyage referral_from_facility_id vide
        ref = d.get("referral_from_facility_id")
        if ref is not None and str(ref).strip() == "":
            d["referral_from_facility_id"] = None

        return d
