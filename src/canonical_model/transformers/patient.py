"""Transformateur Silver vers CanonicalPatient avec jointure Master Patient Index."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.canonical_model.patient import CanonicalPatient
from src.canonical_model.transformers.base import BaseTransformer

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager


class PatientTransformer(BaseTransformer[CanonicalPatient]):
    """Transformateur de l'entité Patient intégrant la résolution MPI (TG-MPI-...)."""

    entity_type = "patient"
    model_cls = CanonicalPatient

    def __init__(
        self,
        quarantine_manager: QuarantineManager | None = None,
        mpi_linkage: dict[str, str] | Any | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(quarantine_manager=quarantine_manager, **kwargs)
        if isinstance(mpi_linkage, dict):
            self.mpi_map = mpi_linkage
        elif hasattr(mpi_linkage, "to_pandas"):
            df = mpi_linkage.to_pandas()
            self.mpi_map = dict(zip(df["source_patient_id"], df["mpi_id"], strict=False))
        elif hasattr(mpi_linkage, "set_index"):
            self.mpi_map = dict(
                zip(mpi_linkage["source_patient_id"], mpi_linkage["mpi_id"], strict=False)
            )
        else:
            self.mpi_map = {}

    def _prepare_row(self, row: dict[str, Any], **context: Any) -> dict[str, Any]:
        d = dict(row)
        d = self._ensure_traceability(d, default_file="patients.parquet", id_field="patient_id")

        # Résolution de l'identifiant MPI
        mpi_map = context.get("mpi_map") or context.get("mpi_linkage") or self.mpi_map
        if "mpi_id" not in d or not d["mpi_id"]:
            pat_id = d.get("patient_id")
            if pat_id and mpi_map and pat_id in mpi_map:
                d["mpi_id"] = mpi_map[pat_id]
            elif pat_id and str(pat_id).startswith("TG-MPI-"):
                d["mpi_id"] = str(pat_id)
            elif pat_id:
                d["mpi_id"] = f"TG-MPI-{pat_id}"

        # Nettoyage téléphone vide -> None
        if d.get("phone_number") is not None and str(d["phone_number"]).strip() == "":
            d["phone_number"] = None

        return d
