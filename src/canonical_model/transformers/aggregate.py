"""Transformateur pour les indicateurs statistiques agrégés DHIS2 vers CanonicalAggregateIndicator."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from src.canonical_model.aggregate import CanonicalAggregateIndicator
from src.canonical_model.transformers.base import BaseTransformer

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager

logger = logging.getLogger(__name__)

FORBIDDEN_PATIENT_KEYS: frozenset[str] = frozenset(
    {"patient_id", "mpi_id", "subject", "subject_id", "encounter_id"}
)


class AggregateTransformer(BaseTransformer[CanonicalAggregateIndicator]):
    """Transforme les enregistrements de données DHIS2 en CanonicalAggregateIndicator avec étanchéité absolue."""

    entity_type = "aggregate"
    model_cls = CanonicalAggregateIndicator

    def __init__(
        self,
        quarantine_manager: QuarantineManager | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(quarantine_manager=quarantine_manager, **kwargs)

    def _prepare_row(self, row: dict[str, Any], **_context: Any) -> dict[str, Any]:
        d = dict(row)

        # 1. Vérification de l'étanchéité absolue (interdiction formelle des identifiants individuels)
        violation = FORBIDDEN_PATIENT_KEYS.intersection(d.keys())
        if violation:
            raise ValueError(
                f"Absolute segregation violation: CanonicalAggregateIndicator cannot contain patient references: {sorted(violation)}"
            )

        # 2. Coercition de value en int
        if "value" in d and d["value"] is not None:
            d["value"] = int(float(d["value"]))

        # 3. Identifiant composite
        de_id = str(d.get("data_element_id", "")).strip()
        period = str(d.get("period", "")).strip()
        ou_id = str(d.get("org_unit_id", "")).strip()
        if not d.get("indicator_id"):
            d["indicator_id"] = f"IND_{de_id}_{period}_{ou_id}"

        # 4. Traçabilité
        d = self._ensure_traceability(
            d, default_file="dhis2_data_values.parquet", id_field="indicator_id"
        )
        return d
