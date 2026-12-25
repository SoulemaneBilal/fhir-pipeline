"""Transformateurs Silver vers CanonicalCondition, CanonicalObservation et CanonicalMedication."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.canonical_model.condition import CanonicalCondition
from src.canonical_model.medication import CanonicalMedication
from src.canonical_model.observation import CanonicalObservation
from src.canonical_model.transformers.base import BaseTransformer

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager


class ConditionTransformer(BaseTransformer[CanonicalCondition]):
    """Transformateur des diagnostics cliniques prioritaires du Togo (VAL-002)."""

    entity_type = "condition"
    model_cls = CanonicalCondition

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
        d = self._ensure_traceability(d, default_file="conditions.parquet", id_field="condition_id")

        mpi_map = context.get("mpi_map") or self.mpi_map
        if ("mpi_id" not in d or not d["mpi_id"]) and mpi_map:
            pat_id = d.get("patient_id")
            if pat_id and pat_id in mpi_map:
                d["mpi_id"] = mpi_map[pat_id]

        if "code" not in d or not d["code"]:
            d["code"] = d.get("icd10_code")

        return d


class ObservationTransformer(BaseTransformer[CanonicalObservation]):
    """Transformateur des examens et constantes vitales avec gestion stricte des NaN."""

    entity_type = "observation"
    model_cls = CanonicalObservation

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
        d = self._ensure_traceability(
            d, default_file="observations.parquet", id_field="observation_id"
        )

        mpi_map = context.get("mpi_map") or self.mpi_map
        if ("mpi_id" not in d or not d["mpi_id"]) and mpi_map:
            pat_id = d.get("patient_id")
            if pat_id and pat_id in mpi_map:
                d["mpi_id"] = mpi_map[pat_id]

        # Normalisation chaîne vide pour value_string et value_unit
        if (
            "value_string" in d
            and isinstance(d["value_string"], str)
            and not d["value_string"].strip()
        ):
            d["value_string"] = None
        if "value_unit" in d and isinstance(d["value_unit"], str) and not d["value_unit"].strip():
            d["value_unit"] = None
        if "unit" in d and isinstance(d["unit"], str) and not d["unit"].strip():
            d["unit"] = None

        return d


class MedicationTransformer(BaseTransformer[CanonicalMedication]):
    """Transformateur des ordonnances et prescriptions conformes à l'ATC OMS."""

    entity_type = "medication"
    model_cls = CanonicalMedication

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
        d = self._ensure_traceability(
            d, default_file="prescriptions.parquet", id_field="prescription_id"
        )

        mpi_map = context.get("mpi_map") or self.mpi_map
        if ("mpi_id" not in d or not d["mpi_id"]) and mpi_map:
            pat_id = d.get("patient_id")
            if pat_id and pat_id in mpi_map:
                d["mpi_id"] = mpi_map[pat_id]

        if not d.get("medication_id") and d.get("prescription_id"):
            d["medication_id"] = d["prescription_id"]

        if (
            "dosage_instruction" in d
            and isinstance(d["dosage_instruction"], str)
            and not d["dosage_instruction"].strip()
        ):
            d["dosage_instruction"] = None

        return d
