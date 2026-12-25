"""Transformateur multi-tables pour la synthèse des épisodes obstétricaux SMI et veto INV-02."""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Any

from src.canonical_model.pregnancy import CanonicalPregnancy
from src.canonical_model.transformers.base import BaseTransformer

if TYPE_CHECKING:
    from src.canonical_model.quarantine import QuarantineManager

logger = logging.getLogger(__name__)

MALE_GENDERS: frozenset[str] = frozenset({"male", "m", "homme", "masculin"})


class PregnancyTransformer(BaseTransformer[CanonicalPregnancy]):
    """Synthétise les conditions SMI, observations d'âge gestationnel et prescriptions vers CanonicalPregnancy."""

    entity_type = "pregnancy"
    model_cls = CanonicalPregnancy

    def __init__(
        self,
        patients_map: dict[str, Any] | None = None,
        obs_map: dict[str, Any] | None = None,
        prescriptions_map: dict[str, Any] | None = None,
        encounters_map: dict[str, Any] | None = None,
        quarantine_manager: QuarantineManager | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(quarantine_manager=quarantine_manager, **kwargs)
        self.patients_map = patients_map or {}
        self.obs_map = obs_map or {}
        self.prescriptions_map = prescriptions_map or {}
        self.encounters_map = encounters_map or {}

    def _prepare_row(self, row: dict[str, Any], **context: Any) -> dict[str, Any]:
        pats = (
            context.get("patients_map")
            if context.get("patients_map") is not None
            else self.patients_map
        )
        obs = context.get("obs_map") if context.get("obs_map") is not None else self.obs_map
        encs = (
            context.get("encounters_map")
            if context.get("encounters_map") is not None
            else self.encounters_map
        )

        d = dict(row)
        pat_id = d.get("patient_id")
        enc_id = d.get("encounter_id")
        cond_id = d.get("condition_id")

        # 1. Vérification stricte du sexe patient (Invariant biologique INV-02)
        patient_info = pats.get(pat_id, {}) if (pat_id and pats) else {}
        gender = d.get("patient_gender") or patient_info.get("gender")
        if gender:
            norm_gender = str(gender).strip().lower()
            if norm_gender in MALE_GENDERS:
                raise ValueError(
                    f"INV-02 violation: Pregnancy cannot be associated with a male patient (gender='{gender}')"
                )
            d["patient_gender"] = gender

        # 2. Enrichissement MPI
        if not d.get("mpi_id") and patient_info.get("mpi_id"):
            d["mpi_id"] = patient_info["mpi_id"]

        # 3. Enrichissement de la structure sanitaire
        if not d.get("facility_id") and enc_id and encs and enc_id in encs:
            enc_data = encs[enc_id]
            if isinstance(enc_data, dict):
                d["facility_id"] = enc_data.get("facility_id")
            elif isinstance(enc_data, str):
                d["facility_id"] = enc_data

        # 4. Corrélation de l'âge gestationnel (LOINC 11884-4)
        if (
            ("gestational_age_weeks" not in d or d["gestational_age_weeks"] is None)
            and enc_id
            and obs
            and enc_id in obs
        ):
            obs_data = obs[enc_id]
            if isinstance(obs_data, dict) and "gestational_age_weeks" in obs_data:
                d["gestational_age_weeks"] = obs_data["gestational_age_weeks"]
            elif isinstance(obs_data, (int, float)):
                d["gestational_age_weeks"] = float(obs_data)

        # 5. Dérivation du statut et du mode d'accouchement selon le code CIM-10
        icd_code = str(d.get("icd10_code", "")).strip().upper()
        if icd_code == "O80":
            d["is_delivery"] = True
            d["delivery_type"] = "spontaneous_vaginal"
            d["pregnancy_status"] = "delivered"
        elif icd_code == "O82":
            d["is_delivery"] = True
            d["delivery_type"] = "cesarean"
            d["pregnancy_status"] = "delivered"
        elif icd_code.startswith("O"):
            d["is_delivery"] = True
            d["delivery_type"] = "assisted"
            d["pregnancy_status"] = "delivered"
        else:
            d["is_delivery"] = False
            d["delivery_type"] = "none"
            if "pregnancy_status" not in d or not d["pregnancy_status"]:
                d["pregnancy_status"] = "active"

        # 6. ID de grossesse déterministe si absent
        if not d.get("pregnancy_id"):
            seed = f"pregnancy:{pat_id}:{cond_id or enc_id or ''}"
            d["pregnancy_id"] = str(uuid.uuid5(uuid.NAMESPACE_DNS, seed))

        # 7. Date d'enregistrement de repli
        if not d.get("recorded_date"):
            if d.get("onset_date"):
                d["recorded_date"] = d["onset_date"]
            elif d.get("created_at"):
                d["recorded_date"] = str(d["created_at"])[:10]

        d = self._ensure_traceability(d, default_file="conditions.parquet", id_field="pregnancy_id")
        allowed_keys = set(CanonicalPregnancy.model_fields.keys())
        return {k: v for k, v in d.items() if k in allowed_keys}

    def transform(
        self,
        row: dict[str, Any] | Any,
        patients_map: dict[str, Any] | None = None,
        obs_map: dict[str, Any] | None = None,
        prescriptions_map: dict[str, Any] | None = None,
        encounters_map: dict[str, Any] | None = None,
        **context: Any,
    ) -> CanonicalPregnancy:
        ctx = dict(context)
        if patients_map is not None:
            ctx["patients_map"] = patients_map
        if obs_map is not None:
            ctx["obs_map"] = obs_map
        if prescriptions_map is not None:
            ctx["prescriptions_map"] = prescriptions_map
        if encounters_map is not None:
            ctx["encounters_map"] = encounters_map
        return super().transform(row, **ctx)

    def transform_safe(
        self,
        row: dict[str, Any] | Any,
        patients_map: dict[str, Any] | None = None,
        obs_map: dict[str, Any] | None = None,
        prescriptions_map: dict[str, Any] | None = None,
        encounters_map: dict[str, Any] | None = None,
        quarantine: QuarantineManager | None = None,
        **context: Any,
    ) -> CanonicalPregnancy | None:
        ctx = dict(context)
        if patients_map is not None:
            ctx["patients_map"] = patients_map
        if obs_map is not None:
            ctx["obs_map"] = obs_map
        if prescriptions_map is not None:
            ctx["prescriptions_map"] = prescriptions_map
        if encounters_map is not None:
            ctx["encounters_map"] = encounters_map
        return super().transform_safe(row, quarantine=quarantine, **ctx)
