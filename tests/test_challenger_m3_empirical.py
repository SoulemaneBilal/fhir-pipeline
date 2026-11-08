"""Adversarial empirical challenge test suite for Milestone M3.

Verifies:
1. Biological invariant INV-02:
   - Rejection of male pregnancy attempts to quarantine with VAL_ERR_CLINICAL_CONSISTENCY.
   - Direct patient_gender variants and resolved patients_map lookup.
   - Model-level validator enforcement and female pregnancy nominal pass.
2. PEV sentinel repair:
   - Deterministic resolution of all 28 hospital sentinels in silver immunizations via parent encounters.
   - Comprehensive sentinel token coverage (-1, 999, -999, 9999, NA, ND, N/A, INCONNU, etc.).
   - Quarantine routing with VAL_ERR_SENTINEL_UNRESOLVED for unresolvable or corrupted parent facility sentinels.
3. Observation NaN / empty string handling:
   - Quarantine routing under VAL_ERR_PYDANTIC without crashing when both quantitative and qualitative values are missing.
   - Successful acceptance when either quantitative or qualitative value is present.
   - Empirical audit of all 42 quarantined observations in real data/silver/observations.parquet.
4. Medication posology:
   - Rejection of non-positive quantities (<= 0) and durations (<= 0) to quarantine under VAL_ERR_RANGE.
   - Acceptance of strictly positive posology values.
   - Verification of 100% positive posology in silver prescriptions.
5. Lakehouse Parquet and Strict Pydantic v2 compliance:
   - Real-world lakehouse generation roundtrip.
   - Bijective reconstruction into strict Pydantic v2 domain models.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from src.canonical_model.models import (
    CanonicalCondition,
    CanonicalEncounter,
    CanonicalFacility,
    CanonicalImmunization,
    CanonicalMedication,
    CanonicalObservation,
    CanonicalPatient,
    CanonicalPregnancy,
)
from src.canonical_model.pipeline import run_canonical_pipeline
from src.canonical_model.quarantine import (
    VAL_ERR_CLINICAL_CONSISTENCY,
    VAL_ERR_PYDANTIC,
    VAL_ERR_RANGE,
    VAL_ERR_SENTINEL_UNRESOLVED,
    QuarantineManager,
)
from src.canonical_model.transformers.clinical import (
    MedicationTransformer,
    ObservationTransformer,
)
from src.canonical_model.transformers.immunization import (
    ImmunizationTransformer,
    _is_sentinel_facility,
)
from src.canonical_model.transformers.pregnancy import PregnancyTransformer

SILVER_DIR = Path("data/silver")


# ==============================================================================
# CHALLENGE 1: BIOLOGICAL INVARIANT INV-02 (MALE PREGNANCY VETO)
# ==============================================================================


class TestInv02BiologicalVetoEmpirical:
    """Empirical challenge for biological invariant INV-02."""

    @pytest.mark.parametrize(
        "gender_variant",
        [
            "male",
            "Male",
            "MALE",
            "homme",
            "Homme",
            "HOMME",
            "m",
            "M",
            "masculin",
            "Masculin",
            "  male  ",
            " homme \t",
        ],
    )
    def test_male_pregnancy_direct_gender_variants(self, gender_variant: str) -> None:
        """Adversarially challenge pregnancy transformation with diverse male gender representations."""
        qm = QuarantineManager()
        transformer = PregnancyTransformer(quarantine_manager=qm)
        row = {
            "pregnancy_id": f"preg-male-{gender_variant.strip()}",
            "patient_id": f"pat-{gender_variant.strip()}",
            "encounter_id": "enc-01",
            "patient_gender": gender_variant,
            "icd10_code": "Z34.0",
            "recorded_date": "2025-01-15",
            "source_file": "conditions.parquet",
            "source_row": 1,
            "source_id": f"COND-MALE-{gender_variant.strip()}",
        }

        res = transformer.transform_safe(row)
        assert res is None, f"Male pregnancy with gender='{gender_variant}' must return None"
        records = qm.get_records()
        assert len(records) == 1
        rec = records[0]
        assert rec.error_code == VAL_ERR_CLINICAL_CONSISTENCY, (
            f"Expected VAL_ERR_CLINICAL_CONSISTENCY, got {rec.error_code}"
        )
        assert "INV-02" in rec.error_message
        assert rec.entity_type == "pregnancy"

    def test_male_pregnancy_resolved_via_patients_map(self) -> None:
        """Male patient identified through patients_map must be rejected with VAL_ERR_CLINICAL_CONSISTENCY."""
        qm = QuarantineManager()
        patients_map = {"pat-male-resolved": {"gender": "Homme", "birth_date": "1992-04-10"}}
        transformer = PregnancyTransformer(patients_map=patients_map, quarantine_manager=qm)
        row = {
            "pregnancy_id": "preg-male-resolved",
            "patient_id": "pat-male-resolved",
            "encounter_id": "enc-02",
            "icd10_code": "O80",
            "recorded_date": "2025-01-15",
            "source_file": "conditions.parquet",
            "source_row": 2,
            "source_id": "COND-MALE-MAP",
        }

        res = transformer.transform_safe(row)
        assert res is None
        records = qm.get_records()
        assert len(records) == 1
        assert records[0].error_code == VAL_ERR_CLINICAL_CONSISTENCY
        assert "INV-02" in records[0].error_message

    def test_female_pregnancy_nominal_pass(self) -> None:
        """Female pregnancy must be transformed successfully without quarantine routing."""
        qm = QuarantineManager()
        patients_map = {"pat-female-01": {"gender": "female", "birth_date": "1998-05-12"}}
        transformer = PregnancyTransformer(patients_map=patients_map, quarantine_manager=qm)
        row = {
            "pregnancy_id": "preg-female-01",
            "patient_id": "pat-female-01",
            "encounter_id": "enc-female-01",
            "patient_gender": "female",
            "icd10_code": "Z34.0",
            "recorded_date": "2025-01-15",
            "source_file": "conditions.parquet",
            "source_row": 3,
            "source_id": "COND-FEMALE-01",
            "content_hash": "a" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }

        res = transformer.transform_safe(row)
        assert res is not None
        assert isinstance(res, CanonicalPregnancy)
        assert res.patient_id == "pat-female-01"
        assert res.is_delivery is False
        assert len(qm.get_records()) == 0


# ==============================================================================
# CHALLENGE 2: PEV SENTINEL REPAIR
# ==============================================================================


class TestPevSentinelRepairEmpirical:
    """Empirical challenge for Immunization facility sentinel repair."""

    def test_real_silver_28_sentinels_deterministically_repaired(self) -> None:
        """Verify that all 28 sentinels in data/silver/immunizations.parquet are repaired via encounters."""
        df_imm = pd.read_parquet(SILVER_DIR / "immunizations.parquet")
        df_enc = pd.read_parquet(SILVER_DIR / "encounters.parquet")

        enc_map = {
            row["encounter_id"]: {"facility_id": row["facility_id"]} for _, row in df_enc.iterrows()
        }

        sentinel_mask = df_imm["facility_id"].apply(_is_sentinel_facility)
        sentinel_rows = df_imm[sentinel_mask]
        assert len(sentinel_rows) == 28, (
            f"Expected exactly 28 sentinel rows, found {len(sentinel_rows)}"
        )

        qm = QuarantineManager()
        transformer = ImmunizationTransformer(encounters_map=enc_map, quarantine_manager=qm)

        repaired_count = 0
        for _, row in sentinel_rows.iterrows():
            row_dict = row.to_dict()
            res = transformer.transform_safe(row_dict)
            assert res is not None, (
                f"Failed to transform sentinel row {row_dict.get('immunization_id')}"
            )
            assert not _is_sentinel_facility(res.facility_id), (
                f"Resulting facility_id is still a sentinel: {res.facility_id}"
            )
            expected_fac = enc_map[row_dict["encounter_id"]]["facility_id"]
            assert res.facility_id == expected_fac, (
                f"Expected facility {expected_fac}, got {res.facility_id}"
            )
            repaired_count += 1

        assert repaired_count == 28
        assert len(qm.get_records()) == 0, "No validly repaired sentinels should be quarantined"

    @pytest.mark.parametrize(
        "sentinel_val",
        [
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
            "",
            "   ",
            None,
            -1,
            999,
            -1.0,
            999.0,
        ],
    )
    def test_exhaustive_sentinel_catalog_repair(self, sentinel_val: Any) -> None:
        """Verify repair across comprehensive catalog of sentinel representations."""
        enc_map = {"ENC-VALID-PARENT": {"facility_id": "003b4c9e-e900-551e-9c27-ca6c73504e81"}}
        qm = QuarantineManager()
        transformer = ImmunizationTransformer(encounters_map=enc_map, quarantine_manager=qm)
        row = {
            "immunization_id": "50000000-0000-0000-0000-000000000099",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "ENC-VALID-PARENT",
            "facility_id": sentinel_val,
            "vaccine_code": "PENTA",
            "vaccine_display": "Pentavalent",
            "vaccine_name": "PENTA 1",
            "atc_code": "J07CA06",
            "dose_number": 1,
            "lot_number": "LOT-99",
            "occurrence_date": "2025-01-15",
            "status": "completed",
            "source_file": "immunizations.parquet",
            "source_row": 99,
            "source_id": "IMM-SENTINEL-TEST",
        }

        res = transformer.transform_safe(row)
        assert res is not None
        assert res.facility_id == "003b4c9e-e900-551e-9c27-ca6c73504e81"
        assert len(qm.get_records()) == 0

    def test_unresolvable_sentinel_quarantined_with_proper_error(self) -> None:
        """Sentinel that cannot be resolved from parent encounter must be quarantined with VAL_ERR_SENTINEL_UNRESOLVED."""
        qm = QuarantineManager()
        transformer = ImmunizationTransformer(encounters_map={}, quarantine_manager=qm)
        row = {
            "immunization_id": "50000000-0000-0000-0000-000000000098",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "ENC-UNKNOWN-OR-MISSING",
            "facility_id": "-1",
            "vaccine_code": "BCG",
            "dose_number": 1,
            "occurrence_date": "2025-01-15",
            "source_file": "immunizations.parquet",
            "source_row": 98,
            "source_id": "IMM-UNRESOLVABLE",
        }

        res = transformer.transform_safe(row)
        assert res is None
        records = qm.get_records()
        assert len(records) == 1
        assert records[0].error_code == VAL_ERR_SENTINEL_UNRESOLVED
        assert "Sentinel" in records[0].error_message

    def test_cascading_sentinel_parent_quarantined(self) -> None:
        """When parent encounter facility is itself a sentinel, immunization must be quarantined."""
        enc_map = {"ENC-CORRUPT-PARENT": {"facility_id": "INCONNU"}}
        qm = QuarantineManager()
        transformer = ImmunizationTransformer(encounters_map=enc_map, quarantine_manager=qm)
        row = {
            "immunization_id": "50000000-0000-0000-0000-000000000097",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "ENC-CORRUPT-PARENT",
            "facility_id": "999",
            "vaccine_code": "BCG",
            "dose_number": 1,
            "occurrence_date": "2025-01-15",
            "source_file": "immunizations.parquet",
            "source_row": 97,
            "source_id": "IMM-CASCADING",
        }

        res = transformer.transform_safe(row)
        assert res is None
        records = qm.get_records()
        assert len(records) == 1
        assert records[0].error_code == VAL_ERR_SENTINEL_UNRESOLVED


# ==============================================================================
# CHALLENGE 3: OBSERVATION NaN AND EMPTY STRING HANDLING
# ==============================================================================


class TestObservationNanEmptyStringEmpirical:
    """Empirical challenge for Observation missing value and NaN handling."""

    @pytest.mark.parametrize(
        ("val_quantity", "val_string"),
        [
            (float("nan"), None),
            (float("nan"), ""),
            (float("nan"), "   "),
            (None, ""),
            (None, "   \t \n"),
            (None, None),
        ],
    )
    def test_obs_missing_values_routed_to_quarantine_under_pydantic(
        self, val_quantity: Any, val_string: Any
    ) -> None:
        """Rows lacking both quantitative and qualitative values must be quarantined under VAL_ERR_PYDANTIC."""
        qm = QuarantineManager()
        transformer = ObservationTransformer(quarantine_manager=qm)
        row = {
            "observation_id": "obs-nan-test-01",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "category": "vital-signs",
            "loinc_code": "8310-5",
            "value_quantity": val_quantity,
            "value_string": val_string,
            "observation_datetime": "2025-01-15T09:00:00Z",
            "source_file": "observations.parquet",
            "source_row": 1,
            "source_id": "OBS-NAN-01",
        }

        res = transformer.transform_safe(row)
        assert res is None, "Observation lacking any measurement value must return None"
        records = qm.get_records()
        assert len(records) == 1
        rec = records[0]
        assert rec.error_code == VAL_ERR_PYDANTIC
        assert "value_quantity" in rec.error_message or "value_string" in rec.error_message

    def test_obs_nan_with_valid_string_accepted(self) -> None:
        """Quantitative NaN with valid qualitative result (e.g., TDR Positif) must pass."""
        qm = QuarantineManager()
        transformer = ObservationTransformer(quarantine_manager=qm)
        row = {
            "observation_id": "obs-lab-positif-01",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "category": "laboratory",
            "loinc_code": "58900-2",
            "value_quantity": float("nan"),
            "value_string": "Positif",
            "observation_datetime": "2025-01-15T09:00:00Z",
            "source_file": "observations.parquet",
            "source_row": 2,
            "source_id": "OBS-LAB-01",
            "content_hash": "b" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }

        res = transformer.transform_safe(row)
        assert res is not None
        assert res.value_quantity is None
        assert res.value_string == "Positif"
        assert len(qm.get_records()) == 0

    def test_obs_valid_quantity_with_empty_string_accepted(self) -> None:
        """Quantitative float with empty string qualitative value must pass."""
        qm = QuarantineManager()
        transformer = ObservationTransformer(quarantine_manager=qm)
        row = {
            "observation_id": "obs-vital-temp-01",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "category": "vital-signs",
            "loinc_code": "8310-5",
            "value_quantity": 38.5,
            "value_string": "",
            "observation_datetime": "2025-01-15T09:00:00Z",
            "source_file": "observations.parquet",
            "source_row": 3,
            "source_id": "OBS-VITAL-01",
            "content_hash": "c" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }

        res = transformer.transform_safe(row)
        assert res is not None
        assert res.value_quantity == 38.5
        assert res.value_string is None
        assert len(qm.get_records()) == 0

    def test_real_silver_observations_quarantine_breakdown(self) -> None:
        """Forensically audit real data/silver/observations.parquet for 1,758 accepted and 42 quarantined."""
        df_obs = pd.read_parquet(SILVER_DIR / "observations.parquet")
        assert len(df_obs) == 1800

        qm = QuarantineManager()
        transformer = ObservationTransformer(quarantine_manager=qm)
        result = transformer.transform_table(df_obs)

        assert len(result.accepted) == 1758
        assert result.quarantined == 42
        records = qm.get_records()
        assert len(records) == 42

        for r in records:
            assert r.error_code == VAL_ERR_PYDANTIC
            data = json.loads(r.raw_data)
            vq = data.get("value_quantity")
            vs = data.get("value_string")
            is_vq_empty = vq is None or (isinstance(vq, float) and math.isnan(vq))
            is_vs_empty = vs is None or (isinstance(vs, str) and not vs.strip())
            assert is_vq_empty and is_vs_empty


# ==============================================================================
# CHALLENGE 4: MEDICATION POSOLOGY VALIDATION
# ==============================================================================


class TestMedicationPosologyEmpirical:
    """Empirical challenge for strictly positive posology (quantity > 0, duration_days > 0)."""

    @pytest.mark.parametrize("invalid_qty", [0.0, -1.0, -50.0, -0.001])
    def test_medication_non_positive_quantity_quarantined(self, invalid_qty: float) -> None:
        """Quantity <= 0 must be rejected to quarantine with VAL_ERR_RANGE."""
        qm = QuarantineManager()
        transformer = MedicationTransformer(quarantine_manager=qm)
        row = {
            "prescription_id": "40000000-0000-0000-0000-000000000001",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "atc_code": "P01BF01",
            "atc_display": "Artéméther et luméfantrine",
            "medication_name": "Artéméther / Luméfantrine 20/120mg",
            "quantity": invalid_qty,
            "duration_days": 3,
            "status": "completed",
            "source_file": "prescriptions.parquet",
            "source_row": 1,
            "source_id": "MED-INV-QTY",
        }

        res = transformer.transform_safe(row)
        assert res is None
        records = qm.get_records()
        assert len(records) == 1
        assert records[0].error_code == VAL_ERR_RANGE
        assert "quantity" in records[0].error_message

    @pytest.mark.parametrize("invalid_duration", [0, -1, -10])
    def test_medication_non_positive_duration_quarantined(self, invalid_duration: int) -> None:
        """Duration <= 0 must be rejected to quarantine with VAL_ERR_RANGE."""
        qm = QuarantineManager()
        transformer = MedicationTransformer(quarantine_manager=qm)
        row = {
            "prescription_id": "40000000-0000-0000-0000-000000000002",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "atc_code": "P01BF01",
            "atc_display": "Artéméther et luméfantrine",
            "medication_name": "Artéméther / Luméfantrine 20/120mg",
            "quantity": 6.0,
            "duration_days": invalid_duration,
            "status": "completed",
            "source_file": "prescriptions.parquet",
            "source_row": 2,
            "source_id": "MED-INV-DUR",
        }

        res = transformer.transform_safe(row)
        assert res is None
        records = qm.get_records()
        assert len(records) == 1
        assert records[0].error_code == VAL_ERR_RANGE
        assert "duration_days" in records[0].error_message

    def test_medication_strictly_positive_accepted(self) -> None:
        """Strictly positive boundary posology values must succeed."""
        qm = QuarantineManager()
        transformer = MedicationTransformer(quarantine_manager=qm)
        row = {
            "prescription_id": "40000000-0000-0000-0000-000000000003",
            "patient_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "encounter_id": "10000000-0000-0000-0000-000000000001",
            "atc_code": "P01BF01",
            "atc_display": "Artéméther et luméfantrine",
            "medication_name": "Artéméther / Luméfantrine 20/120mg",
            "quantity": 0.001,
            "duration_days": 1,
            "status": "completed",
            "source_file": "prescriptions.parquet",
            "source_row": 3,
            "source_id": "MED-POS-BOUND",
            "content_hash": "d" * 64,
            "ingested_at": "2025-01-15T09:00:00Z",
        }

        res = transformer.transform_safe(row)
        assert res is not None
        assert res.quantity == 0.001
        assert res.duration_days == 1
        assert len(qm.get_records()) == 0

    def test_real_silver_prescriptions_all_strictly_positive(self) -> None:
        """Verify that 100% of the 1,302 silver prescriptions have positive quantity and duration."""
        df_med = pd.read_parquet(SILVER_DIR / "prescriptions.parquet")
        assert len(df_med) == 1302
        assert (df_med["quantity"] <= 0).sum() == 0
        assert (df_med["duration_days"] <= 0).sum() == 0


# ==============================================================================
# CHALLENGE 5: LAKEHOUSE PARQUET & STRICT PYDANTIC V2 COMPLIANCE
# ==============================================================================


class TestLakehouseParquetAndPydanticCompliance:
    """Empirical challenge for full pipeline execution, lakehouse persistence, and Pydantic roundtrip."""

    def test_run_canonical_pipeline_lakehouse_outputs(self, tmp_path: Path) -> None:
        """Run the complete pipeline against real silver/reference data in a sandbox."""
        out_dir = tmp_path / "canonical"
        quar_dir = tmp_path / "quarantine"

        result = run_canonical_pipeline(
            silver_dir=SILVER_DIR,
            output_dir=out_dir,
            quarantine_dir=quar_dir,
        )

        # Expected counts per milestone specification
        assert result.total_accepted == 12534
        assert result.total_quarantined == 42

        assert result.entity_counts["facility"]["accepted"] == 185
        assert result.entity_counts["patient"]["accepted"] == 1015
        assert result.entity_counts["encounter"]["accepted"] == 1302
        assert result.entity_counts["condition"]["accepted"] == 1302
        assert result.entity_counts["observation"]["accepted"] == 1758
        assert result.entity_counts["medication"]["accepted"] == 1302
        assert result.entity_counts["immunization"]["accepted"] == 305
        assert result.entity_counts["pregnancy"]["accepted"] == 85
        assert result.entity_counts["indicator"]["accepted"] == 5280

        assert result.entity_counts["observation"]["quarantined"] == 42
        assert result.entity_counts["facility"]["quarantined"] == 0
        assert result.entity_counts["patient"]["quarantined"] == 0
        assert result.entity_counts["encounter"]["quarantined"] == 0
        assert result.entity_counts["condition"]["quarantined"] == 0
        assert result.entity_counts["medication"]["quarantined"] == 0
        assert result.entity_counts["immunization"]["quarantined"] == 0
        assert result.entity_counts["pregnancy"]["quarantined"] == 0
        assert result.entity_counts["indicator"]["quarantined"] == 0

        # Check Lakehouse files existence
        expected_files = [
            out_dir / "facility.parquet",
            out_dir / "patients.parquet",
            out_dir / "encounters.parquet",
            out_dir / "conditions.parquet",
            out_dir / "observations.parquet",
            out_dir / "medications.parquet",
            out_dir / "immunizations.parquet",
            out_dir / "pregnancy.parquet",
            out_dir / "aggregate_indicators.parquet",
        ]
        for f in expected_files:
            assert f.exists(), f"Missing lakehouse table {f.name}"
            df = pd.read_parquet(f)
            assert len(df) > 0, f"Table {f.name} is unexpectedly empty"

        # Check quarantine parquet
        quar_file = quar_dir / "canonical_quarantine.parquet"
        assert quar_file.exists()
        df_quar = pd.read_parquet(quar_file)
        assert len(df_quar) == 42
        assert (df_quar["error_code"] == VAL_ERR_PYDANTIC).all()

    def test_strict_pydantic_roundtrip_from_persisted_parquet(self, tmp_path: Path) -> None:
        """Every record in every persisted parquet table must pass model_validate in strict Pydantic v2."""
        out_dir = tmp_path / "canonical"
        quar_dir = tmp_path / "quarantine"

        run_canonical_pipeline(
            silver_dir=SILVER_DIR,
            output_dir=out_dir,
            quarantine_dir=quar_dir,
        )

        mapping: list[tuple[str, type]] = [
            ("facility.parquet", CanonicalFacility),
            ("patients.parquet", CanonicalPatient),
            ("encounters.parquet", CanonicalEncounter),
            ("conditions.parquet", CanonicalCondition),
            ("observations.parquet", CanonicalObservation),
            ("medications.parquet", CanonicalMedication),
            ("immunizations.parquet", CanonicalImmunization),
            ("pregnancy.parquet", CanonicalPregnancy),
        ]

        for filename, model_cls in mapping:
            parquet_path = out_dir / filename
            df = pd.read_parquet(parquet_path)
            for _, row in df.iterrows():
                row_dict = row.dropna().to_dict()
                validated = model_cls.model_validate(row_dict)
                assert isinstance(validated, model_cls)
