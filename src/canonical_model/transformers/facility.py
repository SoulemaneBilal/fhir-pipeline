"""Transformateur Référentiel Géographique vers CanonicalFacility (FOSA)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.canonical_model.facility import CanonicalFacility
from src.canonical_model.transformers.base import BaseTransformer

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager


class FacilityTransformer(BaseTransformer[CanonicalFacility]):
    """Transformateur de géographie sanitaire du Togo vers les structures canoniques."""

    entity_type = "facility"
    model_cls = CanonicalFacility

    def __init__(
        self,
        quarantine_manager: QuarantineManager | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(quarantine_manager=quarantine_manager, **kwargs)

    def _prepare_row(self, row: dict[str, Any], **_context: Any) -> dict[str, Any]:
        d = dict(row)
        d = self._ensure_traceability(
            d, default_file="togo_health_geography.parquet", id_field="facility_id"
        )
        return d
