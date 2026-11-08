"""Adversarial stress-testing suite for Milestone 1 Canonical Pydantic v2 Schemas.

Subject: src/canonical_model (CanonicalBaseModel, 9 Canonical Entities, French aliases).
Focus:
1. Strict mode enforcement (type coercion rejection: int for str, str for int, bool for int/str, float for date).
2. Extra fields forbidden (ConfigDict extra="forbid" verification across all 9 models).
3. Frozen immutability (ConfigDict frozen=True, validate_assignment=True rejection on mutate/delete).
4. Traceability fields (INV-01 SHA-256 regex, negative rows, empty IDs).
5. Domain invariants & boundary edge cases:
   - CanonicalPatient: future birth date, TG-MPI- / TG-NNI- prefixes, gender literals.
   - CanonicalFacility: pyramid levels [1, 4], category literals, WGS84 coordinates bounds.
   - CanonicalEncounter: start/end chronology, status literals, class literals.
   - CanonicalCondition: 9 priority pathology groups, severity, date chronology.
   - CanonicalObservation: value_quantity / value_string mutual absence, empty strings, NaN sentinels.
   - CanonicalMedication: strictly positive quantity and duration (> 0), status literals.
   - CanonicalImmunization: 9 PEV vaccines, dose_number [1, 5].
   - CanonicalPregnancy: INV-02 male pregnancy veto (direct + validation context), gestational age [1, 45].
   - CanonicalAggregateIndicator: absolute segregation from patient/encounter IDs, non-negative value.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from src.canonical_model.base import CanonicalBaseModel
from src.canonical_model.models import (
    CanonicalAggregateIndicator,
    CanonicalCondition,
    CanonicalEncounter,
    CanonicalFacility,
    CanonicalImmunization,
    CanonicalMedication,
    CanonicalObservation,
    CanonicalPatient,
    CanonicalPregnancy,
    Consultation,
    Diagnostic,
    Examen,
    Grossesse,
    IndicateurAgrege,
    IndicateurAgrégé,
    Medicament,
    Médicament,
    Observation,
    Patient,
    Structure,
    Vaccination,
)

ALL_CANONICAL_MODELS = [
    CanonicalPatient,
    CanonicalFacility,
    CanonicalEncounter,
    CanonicalCondition,
    CanonicalObservation,
    CanonicalMedication,
    CanonicalImmunization,
    CanonicalPregnancy,
    CanonicalAggregateIndicator,
]

VALID_HASH = "a" * 64


def base_traceability(**overrides: Any) -> dict[str, Any]:
    """Return standard valid traceability metadata dictionary."""
    data = {
        "source_file": "test_table.parquet",
        "source_row": 0,
        "source_id": "test-uuid-001",
        "content_hash": VALID_HASH,
        "ingested_at": "2025-01-10T08:00:00Z",
        "pipeline_version": "1.0.0",
        "processed_at": "2026-11-07T12:00:00Z",
    }
    data.update(overrides)
    return data


def valid_patient_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="patients.parquet",
        source_id="pat-uuid-001",
    )
    data.update(
        {
            "patient_id": "pat-uuid-001",
            "mpi_id": "TG-MPI-pat-uuid-001",
            "identifier_system": "http://interop-sante.gouv.tg/fhir/sid/patient-mpi",
            "identifier_value": "TG-PAT-0000001",
            "nni": "TG-NNI-12345678",
            "family_name": "KOFFI",
            "given_name": "Ablan",
            "gender": "female",
            "birth_date": "1995-04-12",
            "address_region_code": "TG-MAR",
            "address_district_code": "TG-MAR-LAK",
            "address_city": "Aného",
        }
    )
    data.update(overrides)
    return data


def valid_facility_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="togo_health_geography.parquet",
        source_id="fac-uuid-001",
    )
    data.update(
        {
            "facility_id": "fac-uuid-001",
            "facility_code": "TG-FAC-001",
            "name": "Centre Médico-Social d'Aného",
            "category": "CMS",
            "pyramid_level": 1,
            "district_code": "TG-MAR-LAK",
            "district_name": "Lacs",
            "region_code": "TG-MAR",
            "region_name": "Maritime",
        }
    )
    data.update(overrides)
    return data


def valid_encounter_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="encounters.parquet",
        source_id="enc-uuid-001",
    )
    data.update(
        {
            "encounter_id": "enc-uuid-001",
            "patient_id": "pat-uuid-001",
            "mpi_id": "TG-MPI-pat-uuid-001",
            "facility_id": "fac-uuid-001",
            "encounter_class": "ambulatory",
            "encounter_type": "Consultation prénatale",
            "start_date": "2025-01-15",
            "start_datetime": "2025-01-15T08:30:00Z",
            "end_date": "2025-01-15",
            "end_datetime": "2025-01-15T09:15:00Z",
            "reason_code": "Z34.0",
            "reason_display": "Surveillance de grossesse",
            "status": "finished",
        }
    )
    data.update(overrides)
    return data


def valid_condition_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="conditions.parquet",
        source_id="cond-uuid-001",
    )
    data.update(
        {
            "condition_id": "cond-uuid-001",
            "patient_id": "pat-uuid-001",
            "encounter_id": "enc-uuid-001",
            "pathology_group": "Malaria",
            "icd10_code": "B50.0",
            "icd10_display": "Paludisme grave",
            "clinical_status": "active",
            "verification_status": "confirmed",
            "severity": "severe",
            "onset_date": "2025-01-10",
        }
    )
    data.update(overrides)
    return data


def valid_observation_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="observations.parquet",
        source_id="obs-uuid-001",
    )
    data.update(
        {
            "observation_id": "obs-uuid-001",
            "patient_id": "pat-uuid-001",
            "encounter_id": "enc-uuid-001",
            "category": "vital-signs",
            "loinc_code": "8310-5",
            "loinc_display": "Body Temperature",
            "value_quantity": 38.8,
            "value_unit": "Cel",
            "interpretation": "H",
        }
    )
    data.update(overrides)
    return data


def valid_medication_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="prescriptions.parquet",
        source_id="med-uuid-001",
    )
    data.update(
        {
            "prescription_id": "med-uuid-001",
            "patient_id": "pat-uuid-001",
            "encounter_id": "enc-uuid-001",
            "atc_code": "P01BF01",
            "atc_display": "Artemether and lumefantrine",
            "medication_name": "Coartem 20/120",
            "quantity": 24.0,
            "duration_days": 3,
            "status": "completed",
        }
    )
    data.update(overrides)
    return data


def valid_immunization_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="immunizations.parquet",
        source_id="imm-uuid-001",
    )
    data.update(
        {
            "immunization_id": "imm-uuid-001",
            "patient_id": "pat-uuid-001",
            "encounter_id": "enc-uuid-001",
            "facility_id": "fac-uuid-001",
            "vaccine_code": "PENTA",
            "dose_number": 2,
            "status": "completed",
        }
    )
    data.update(overrides)
    return data


def valid_pregnancy_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="conditions.parquet",
        source_id="preg-uuid-001",
    )
    data.update(
        {
            "pregnancy_id": "preg-uuid-001",
            "patient_id": "pat-uuid-001",
            "encounter_id": "enc-uuid-001",
            "facility_id": "fac-uuid-001",
            "gestational_age_weeks": 24.0,
            "pregnancy_status": "active",
            "recorded_date": "2025-01-15",
            "patient_gender": "female",
        }
    )
    data.update(overrides)
    return data


def valid_aggregate_payload(**overrides: Any) -> dict[str, Any]:
    data = base_traceability(
        source_file="dhis2_data_values.parquet",
        source_id="agg-uuid-001",
    )
    data.update(
        {
            "data_element_id": "DE_MALARIA_CONFIRMED",
            "period": "202401",
            "org_unit_id": "OU_LACS_CMS",
            "value": 45,
        }
    )
    data.update(overrides)
    return data


PAYLOAD_FACTORIES = {
    CanonicalPatient: valid_patient_payload,
    CanonicalFacility: valid_facility_payload,
    CanonicalEncounter: valid_encounter_payload,
    CanonicalCondition: valid_condition_payload,
    CanonicalObservation: valid_observation_payload,
    CanonicalMedication: valid_medication_payload,
    CanonicalImmunization: valid_immunization_payload,
    CanonicalPregnancy: valid_pregnancy_payload,
    CanonicalAggregateIndicator: valid_aggregate_payload,
}


# ==============================================================================
# SECTION 1: STRICT MODE ENFORCEMENT & TYPE COERCION REJECTION
# ==============================================================================


class TestStrictModeTypeRejection:
    """Verify that Pydantic v2 strict=True aggressively rejects type coercion."""

    @pytest.mark.parametrize("model_cls", ALL_CANONICAL_MODELS)
    def test_strict_rejects_int_for_source_file_string(
        self, model_cls: type[CanonicalBaseModel]
    ) -> None:
        payload = PAYLOAD_FACTORIES[model_cls](source_file=12345)
        with pytest.raises(ValidationError) as exc:
            model_cls(**payload)
        assert "source_file" in str(exc.value)

    @pytest.mark.parametrize("model_cls", ALL_CANONICAL_MODELS)
    def test_strict_rejects_str_for_source_row_int(
        self, model_cls: type[CanonicalBaseModel]
    ) -> None:
        payload = PAYLOAD_FACTORIES[model_cls](source_row="42")
        with pytest.raises(ValidationError) as exc:
            model_cls(**payload)
        assert "source_row" in str(exc.value)

    @pytest.mark.parametrize("model_cls", ALL_CANONICAL_MODELS)
    def test_strict_rejects_float_for_source_row_int(
        self, model_cls: type[CanonicalBaseModel]
    ) -> None:
        payload = PAYLOAD_FACTORIES[model_cls](source_row=42.5)
        with pytest.raises(ValidationError) as exc:
            model_cls(**payload)
        assert "source_row" in str(exc.value)

    @pytest.mark.parametrize("model_cls", ALL_CANONICAL_MODELS)
    def test_strict_rejects_bool_for_source_file_string(
        self, model_cls: type[CanonicalBaseModel]
    ) -> None:
        payload = PAYLOAD_FACTORIES[model_cls](source_file=True)
        with pytest.raises(ValidationError) as exc:
            model_cls(**payload)
        assert "source_file" in str(exc.value)

    def test_patient_strict_rejects_int_for_names(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalPatient(**valid_patient_payload(family_name=9999))
        with pytest.raises(ValidationError):
            CanonicalPatient(**valid_patient_payload(given_name=True))

    def test_patient_strict_rejects_str_for_boolean_flags(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalPatient(**valid_patient_payload(is_estimated_birth_date="false"))
        with pytest.raises(ValidationError):
            CanonicalPatient(**valid_patient_payload(estimated_age_flag=1))

    def test_facility_strict_rejects_str_for_pyramid_level(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(pyramid_level="1"))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(pyramid_level=1.0))

    def test_facility_strict_rejects_int_for_active_flag(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(is_active=1))

    def test_medication_strict_rejects_str_for_duration_days(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalMedication(**valid_medication_payload(duration_days="3"))
        with pytest.raises(ValidationError):
            CanonicalMedication(**valid_medication_payload(duration_days=3.5))

    def test_medication_strict_rejects_str_for_quantity(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalMedication(**valid_medication_payload(quantity="24.0"))

    def test_immunization_strict_rejects_str_for_dose_number(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalImmunization(**valid_immunization_payload(dose_number="2"))
        with pytest.raises(ValidationError):
            CanonicalImmunization(**valid_immunization_payload(dose_number=2.0))

    def test_aggregate_strict_rejects_str_or_float_for_value(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalAggregateIndicator(**valid_aggregate_payload(value="45"))
        with pytest.raises(ValidationError):
            CanonicalAggregateIndicator(**valid_aggregate_payload(value=45.5))


# ==============================================================================
# SECTION 2: EXTRA FIELDS FORBIDDEN ON ALL 9 MODELS
# ==============================================================================


class TestExtraFieldsForbidden:
    """Verify extra='forbid' across CanonicalBaseModel and all 9 domain models."""

    def test_base_model_rejects_extra_fields(self) -> None:
        with pytest.raises(ValidationError) as exc:
            CanonicalBaseModel(**base_traceability(malicious_extra="injection"))
        assert "malicious_extra" in str(exc.value)

    @pytest.mark.parametrize("model_cls", ALL_CANONICAL_MODELS)
    def test_all_models_reject_arbitrary_extra_fields(
        self, model_cls: type[CanonicalBaseModel]
    ) -> None:
        payload = PAYLOAD_FACTORIES[model_cls](
            unauthorized_key="value_123",
            another_rogue_key={"nested": True},
        )
        with pytest.raises(ValidationError) as exc:
            model_cls(**payload)
        msg = str(exc.value)
        assert "unauthorized_key" in msg or "another_rogue_key" in msg


# ==============================================================================
# SECTION 3: FROZEN IMMUTABILITY & ATTRIBUTE MUTATION REJECTION
# ==============================================================================


class TestFrozenImmutability:
    """Verify frozen=True prevents mutation and deletion on all models."""

    def test_base_model_frozen_mutation(self) -> None:
        obj = CanonicalBaseModel(**base_traceability())
        with pytest.raises((ValidationError, TypeError)):
            obj.source_row = 100  # type: ignore[misc]

    @pytest.mark.parametrize("model_cls", ALL_CANONICAL_MODELS)
    def test_all_models_frozen_mutation(self, model_cls: type[CanonicalBaseModel]) -> None:
        obj = model_cls(**PAYLOAD_FACTORIES[model_cls]())
        with pytest.raises((ValidationError, TypeError)):
            obj.source_file = "tampered.parquet"  # type: ignore[misc]
        with pytest.raises((ValidationError, TypeError)):
            obj.source_row = 999999  # type: ignore[misc]

    def test_patient_attributes_cannot_be_mutated(self) -> None:
        pat = CanonicalPatient(**valid_patient_payload())
        with pytest.raises((ValidationError, TypeError)):
            pat.family_name = "HACKED"  # type: ignore[misc]
        with pytest.raises((ValidationError, TypeError)):
            pat.birth_date = date(2000, 1, 1)  # type: ignore[misc]

    def test_facility_attributes_cannot_be_mutated(self) -> None:
        fac = CanonicalFacility(**valid_facility_payload())
        with pytest.raises((ValidationError, TypeError)):
            fac.pyramid_level = 4  # type: ignore[misc]

    def test_cannot_delete_attribute(self) -> None:
        pat = CanonicalPatient(**valid_patient_payload())
        with pytest.raises((ValidationError, TypeError)):
            del pat.patient_id  # type: ignore[misc]


# ==============================================================================
# SECTION 4: TRACEABILITY FIELD INVARIANTS (INV-01)
# ==============================================================================


class TestTraceabilityInvariants:
    """Test INV-01: SHA-256 regex, non-negative source_row, empty ID handling."""

    def test_source_file_cannot_be_empty(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalBaseModel(**base_traceability(source_file=""))

    def test_source_id_cannot_be_empty(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalBaseModel(**base_traceability(source_id=""))

    def test_negative_source_row_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalBaseModel(**base_traceability(source_row=-1))
        with pytest.raises(ValidationError):
            CanonicalBaseModel(**base_traceability(source_row=-9999))

    def test_zero_source_row_accepted(self) -> None:
        obj = CanonicalBaseModel(**base_traceability(source_row=0))
        assert obj.source_row == 0

    @pytest.mark.parametrize(
        "bad_hash",
        [
            "",  # empty
            "a" * 63,  # 63 chars (too short)
            "a" * 65,  # 65 chars (too long)
            "z" * 64,  # non-hex chars
            "g" * 64,  # non-hex
            ("a" * 63) + " ",  # trailing whitespace
            " " + ("a" * 63),  # leading whitespace
            "0123456789abcdef" * 3 + "xyz!",  # punctuation
        ],
    )
    def test_invalid_content_hash_rejected(self, bad_hash: str) -> None:
        with pytest.raises(ValidationError):
            CanonicalBaseModel(**base_traceability(content_hash=bad_hash))

    def test_valid_uppercase_and_mixed_hash_accepted(self) -> None:
        upper_hash = "A" * 64
        mixed_hash = "0123456789abcdefABCDEF" * 2 + "0123456789abcdefABCDEF"[0:20]
        assert len(mixed_hash) == 64
        obj1 = CanonicalBaseModel(**base_traceability(content_hash=upper_hash))
        obj2 = CanonicalBaseModel(**base_traceability(content_hash=mixed_hash))
        assert obj1.content_hash == upper_hash
        assert obj2.content_hash == mixed_hash

    def test_naive_datetime_in_traceability_normalized_to_utc(self) -> None:
        naive_dt = datetime(2025, 1, 10, 8, 0, 0)
        obj = CanonicalBaseModel(**base_traceability(ingested_at=naive_dt))
        assert obj.ingested_at.tzinfo == UTC

    def test_invalid_datetime_string_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalBaseModel(**base_traceability(ingested_at="not-a-datetime"))


# ==============================================================================
# SECTION 5: CLINICAL & DOMAIN SPECIFIC ADVERSARIAL STRESS CASES
# ==============================================================================


class TestCanonicalPatientAdversarial:
    """Stress tests for CanonicalPatient / Patient."""

    def test_future_birth_date_rejected(self) -> None:
        tomorrow = date.today() + timedelta(days=1)
        with pytest.raises(ValidationError) as exc:
            CanonicalPatient(**valid_patient_payload(birth_date=tomorrow.isoformat()))
        assert "futur" in str(exc.value)

    def test_today_birth_date_accepted(self) -> None:
        today = date.today()
        pat = CanonicalPatient(**valid_patient_payload(birth_date=today.isoformat()))
        assert pat.birth_date == today

    def test_invalid_date_formats_rejected(self) -> None:
        for bad_date in ["25/09/2003", "2003.09.25", "2023-02-29", "2023-13-01", "invalid"]:
            with pytest.raises(ValidationError):
                CanonicalPatient(**valid_patient_payload(birth_date=bad_date))

    def test_mpi_id_must_start_with_tg_mpi(self) -> None:
        with pytest.raises(ValidationError) as exc:
            CanonicalPatient(**valid_patient_payload(mpi_id="GH-MPI-1234567890"))
        assert "TG-MPI-" in str(exc.value)

    def test_mpi_id_length_boundary(self) -> None:
        # Minimum length is 15 ("TG-MPI-" is 7 chars, + 8 chars = 15)
        short_mpi = "TG-MPI-1234567"  # 14 chars
        with pytest.raises(ValidationError) as exc:
            CanonicalPatient(**valid_patient_payload(mpi_id=short_mpi))
        assert (
            "at least 15" in str(exc.value)
            or "trop court" in str(exc.value)
            or "string_too_short" in str(exc.value)
        )

        valid_15_mpi = "TG-MPI-12345678"  # 15 chars
        pat = CanonicalPatient(**valid_patient_payload(mpi_id=valid_15_mpi))
        assert pat.mpi_id == valid_15_mpi

    def test_nni_must_start_with_tg_nni(self) -> None:
        with pytest.raises(ValidationError) as exc:
            CanonicalPatient(**valid_patient_payload(nni="BEN-NNI-031000059"))
        assert "TG-NNI-" in str(exc.value)

    def test_gender_case_and_value_strictness(self) -> None:
        # Only 'male', 'female', 'other', 'unknown' allowed
        for bad_gender in ["Male", "FEMALE", "M", "F", "homme", "femme", "other "]:
            with pytest.raises(ValidationError):
                CanonicalPatient(**valid_patient_payload(gender=bad_gender))


class TestCanonicalFacilityAdversarial:
    """Stress tests for CanonicalFacility / Structure."""

    def test_pyramid_level_strict_bounds(self) -> None:
        for bad_lvl in [-1, 0, 5, 10]:
            with pytest.raises(ValidationError):
                CanonicalFacility(**valid_facility_payload(pyramid_level=bad_lvl))

        for valid_lvl in [1, 2, 3, 4]:
            fac = CanonicalFacility(**valid_facility_payload(pyramid_level=valid_lvl))
            assert fac.pyramid_level == valid_lvl

    def test_category_literals(self) -> None:
        for bad_cat in ["CLINIC", "DISPENSAIRE", "POSTE_SANTE", "Cabinet"]:
            with pytest.raises(ValidationError):
                CanonicalFacility(**valid_facility_payload(category=bad_cat))

    def test_coordinates_wgs84_bounds(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(latitude=90.0001))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(latitude=-90.0001))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(longitude=180.0001))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(longitude=-180.0001))

        # Togo coordinates nominal check
        fac = CanonicalFacility(**valid_facility_payload(latitude=6.1375, longitude=1.2123))
        assert fac.latitude == 6.1375
        assert fac.longitude == 1.2123

    def test_country_code_constant_enforced(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(country_code="GH"))


class TestCanonicalEncounterAdversarial:
    """Stress tests for CanonicalEncounter / Consultation."""

    def test_start_end_date_chronology_violation_rejected(self) -> None:
        with pytest.raises(ValidationError) as exc:
            CanonicalEncounter(
                **valid_encounter_payload(
                    start_date="2025-01-20",
                    end_date="2025-01-15",
                )
            )
        assert "end_date" in str(exc.value)

    def test_period_start_end_datetime_chronology_violation_rejected(self) -> None:
        with pytest.raises(ValidationError) as exc:
            CanonicalEncounter(
                **valid_encounter_payload(
                    period_start="2025-01-15T10:00:00Z",
                    period_end="2025-01-15T09:00:00Z",
                )
            )
        assert "period_end" in str(exc.value)

    def test_invalid_class_and_status_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalEncounter(**valid_encounter_payload(encounter_class="telehealth"))
        with pytest.raises(ValidationError):
            CanonicalEncounter(**valid_encounter_payload(status="unknown_status"))


class TestCanonicalConditionAdversarial:
    """Stress tests for CanonicalCondition / Diagnostic."""

    def test_pathology_group_must_be_one_of_9_priorities(self) -> None:
        for bad_group in ["COVID", "Cancer", "Cardiology", "Pneumonia", "Hypertension"]:
            with pytest.raises(ValidationError):
                CanonicalCondition(**valid_condition_payload(pathology_group=bad_group))

        # Valid 9 priority groups
        priority_9 = [
            "Malaria",
            "ARI",
            "Diarrhea",
            "HIV",
            "TB",
            "HTA",
            "Diabetes",
            "SMI",
            "Malnutrition",
        ]
        for valid_g in priority_9:
            cond = CanonicalCondition(**valid_condition_payload(pathology_group=valid_g))
            assert cond.pathology_group == valid_g

    def test_empty_icd10_code_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalCondition(**valid_condition_payload(icd10_code=""))


class TestCanonicalObservationAdversarial:
    """Stress tests for CanonicalObservation / Examen."""

    def test_rejection_when_neither_quantity_nor_string_present(self) -> None:
        with pytest.raises(ValidationError) as exc:
            CanonicalObservation(
                **valid_observation_payload(
                    value_quantity=None,
                    value_numeric=None,
                    value_string=None,
                )
            )
        assert "value_quantity" in str(exc.value) or "value_string" in str(exc.value)

    def test_whitespace_only_value_string_rejected_if_quantity_none(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalObservation(
                **valid_observation_payload(
                    value_quantity=None,
                    value_numeric=None,
                    value_string="    ",
                )
            )

    def test_nan_quantity_converted_and_rejected_if_string_none(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalObservation(
                **valid_observation_payload(
                    value_quantity=float("nan"),
                    value_numeric=float("nan"),
                    value_string=None,
                )
            )

    def test_qualitative_without_quantity_accepted(self) -> None:
        obs = CanonicalObservation(
            **valid_observation_payload(
                value_quantity=None,
                value_numeric=None,
                value_unit=None,
                unit=None,
                value_string="Positif",
            )
        )
        assert obs.value_string == "Positif"
        assert obs.value_quantity is None


class TestCanonicalMedicationAdversarial:
    """Stress tests for CanonicalMedication / Médicament."""

    def test_non_positive_quantity_rejected(self) -> None:
        for bad_q in [0.0, -1.0, -0.001]:
            with pytest.raises(ValidationError):
                CanonicalMedication(**valid_medication_payload(quantity=bad_q))

    def test_non_positive_duration_days_rejected(self) -> None:
        for bad_d in [0, -1, -30]:
            with pytest.raises(ValidationError):
                CanonicalMedication(**valid_medication_payload(duration_days=bad_d))

    def test_empty_atc_code_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalMedication(**valid_medication_payload(atc_code=""))


class TestCanonicalImmunizationAdversarial:
    """Stress tests for CanonicalImmunization / Vaccination."""

    def test_dose_number_strictly_1_to_5(self) -> None:
        for bad_dose in [-1, 0, 6, 10]:
            with pytest.raises(ValidationError):
                CanonicalImmunization(**valid_immunization_payload(dose_number=bad_dose))

        for valid_dose in [1, 2, 3, 4, 5]:
            imm = CanonicalImmunization(**valid_immunization_payload(dose_number=valid_dose))
            assert imm.dose_number == valid_dose

    def test_unauthorized_vaccine_code_rejected(self) -> None:
        for bad_vax in ["COVID19", "PFIZER", "MODERNA", "HEPB_STANDALONE", "FLU"]:
            with pytest.raises(ValidationError):
                CanonicalImmunization(**valid_immunization_payload(vaccine_code=bad_vax))


class TestCanonicalPregnancyAdversarial:
    """Stress tests for CanonicalPregnancy / Grossesse including INV-02."""

    def test_male_pregnancy_direct_attribute_rejected_inv02(self) -> None:
        for male_gender in ["male", "Male", "MALE", "m", "M", "homme", "HOMME", "masculin"]:
            with pytest.raises(ValidationError) as exc:
                CanonicalPregnancy(
                    **valid_pregnancy_payload(
                        patient_gender=male_gender,
                    )
                )
            assert "INV-02" in str(exc.value)

    def test_male_pregnancy_context_rejected_inv02(self) -> None:
        # Context-based validation with male patient
        for male_gender in ["male", "homme", "M"]:
            with pytest.raises(ValidationError) as exc:
                CanonicalPregnancy.model_validate(
                    valid_pregnancy_payload(patient_gender=None),
                    context={"gender": male_gender},
                )
            assert "INV-02" in str(exc.value)

    def test_female_pregnancy_accepted_inv02(self) -> None:
        for fem in ["female", "Female", "femme", "F"]:
            preg = CanonicalPregnancy(**valid_pregnancy_payload(patient_gender=fem))
            assert preg.patient_gender == fem

    def test_gestational_age_physiological_bounds(self) -> None:
        for bad_age in [0.0, 0.9, 45.1, 52.0, -5.0]:
            with pytest.raises(ValidationError):
                CanonicalPregnancy(**valid_pregnancy_payload(gestational_age_weeks=bad_age))

        for valid_age in [1.0, 24.5, 40.0, 45.0]:
            preg = CanonicalPregnancy(**valid_pregnancy_payload(gestational_age_weeks=valid_age))
            assert preg.gestational_age_weeks == valid_age


class TestCanonicalAggregateIndicatorAdversarial:
    """Stress tests for CanonicalAggregateIndicator / IndicateurAgrege."""

    def test_absolute_segregation_from_patient_identifiers_rejected(self) -> None:
        """DHIS2 aggregates must NEVER contain individual patient references."""
        forbidden_keys = ["patient_id", "mpi_id", "subject", "subject_id", "encounter_id"]
        for key in forbidden_keys:
            payload = valid_aggregate_payload()
            payload[key] = "pat-uuid-001"
            with pytest.raises(ValidationError) as exc:
                CanonicalAggregateIndicator(**payload)
            assert "segregation" in str(exc.value).lower() or key in str(exc.value)

    def test_negative_aggregate_value_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CanonicalAggregateIndicator(**valid_aggregate_payload(value=-1))
        with pytest.raises(ValidationError):
            CanonicalAggregateIndicator(**valid_aggregate_payload(value=-100))

    def test_zero_aggregate_value_accepted(self) -> None:
        ind = CanonicalAggregateIndicator(**valid_aggregate_payload(value=0))
        assert ind.value == 0

    def test_period_length_bounds(self) -> None:
        # Period min_length=6, max_length=8 (e.g. 202401, 2024Q1, 20240101)
        with pytest.raises(ValidationError):
            CanonicalAggregateIndicator(**valid_aggregate_payload(period="2024"))  # len 4
        with pytest.raises(ValidationError):
            CanonicalAggregateIndicator(**valid_aggregate_payload(period="2024010199"))  # len 10


# ==============================================================================
# SECTION 6: BILINGUAL EXPORT ALIASES INTEGRITY
# ==============================================================================


class TestBilingualAliasesIntegrity:
    """Verify all 9 French aliases are identical to canonical classes."""

    def test_patient_alias(self) -> None:
        assert Patient is CanonicalPatient

    def test_structure_alias(self) -> None:
        assert Structure is CanonicalFacility

    def test_consultation_alias(self) -> None:
        assert Consultation is CanonicalEncounter

    def test_diagnostic_alias(self) -> None:
        assert Diagnostic is CanonicalCondition

    def test_examen_alias(self) -> None:
        assert Examen is CanonicalObservation
        assert Observation is CanonicalObservation

    def test_medicament_aliases(self) -> None:
        assert Medicament is CanonicalMedication
        assert Médicament is CanonicalMedication

    def test_vaccination_alias(self) -> None:
        assert Vaccination is CanonicalImmunization

    def test_grossesse_alias(self) -> None:
        assert Grossesse is CanonicalPregnancy

    def test_indicateur_agrege_aliases(self) -> None:
        assert IndicateurAgrege is CanonicalAggregateIndicator
        assert IndicateurAgrégé is CanonicalAggregateIndicator


# ==============================================================================
# SECTION 7: ADVANCED EDGE CASES, RESILIENCE & FUZZING
# ==============================================================================


class TestAdvancedEdgeCasesAndFuzzing:
    """Stress tests covering sentinel normalization, infinity/nan rejection, and auto-derivations."""

    def test_facility_infinity_coordinates_rejected(self) -> None:
        """Infinity or -Infinity for coordinates must be rejected."""
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(latitude=float("inf")))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(latitude=float("-inf")))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(longitude=float("inf")))
        with pytest.raises(ValidationError):
            CanonicalFacility(**valid_facility_payload(longitude=float("-inf")))

    def test_facility_automatic_pyramid_level_derivation(self) -> None:
        """When pyramid_level is omitted, it should be derived from category."""
        payload = valid_facility_payload()
        payload.pop("pyramid_level")
        fac_chu = CanonicalFacility(**{**payload, "category": "CHU"})
        assert fac_chu.pyramid_level == 4

        fac_chr = CanonicalFacility(**{**payload, "category": "CHR"})
        assert fac_chr.pyramid_level == 3

        fac_chp = CanonicalFacility(**{**payload, "category": "CHP"})
        assert fac_chp.pyramid_level == 2

        fac_cms = CanonicalFacility(**{**payload, "category": "CMS"})
        assert fac_cms.pyramid_level == 1

        fac_usp = CanonicalFacility(**{**payload, "category": "USP"})
        assert fac_usp.pyramid_level == 1

    def test_facility_field_remapping_aliases(self) -> None:
        """facility_name -> name, facility_type -> category, region -> region_code, district -> district_code."""
        payload = base_traceability(
            source_file="togo_health_geography.parquet", source_id="fac-002"
        )
        payload.update(
            {
                "facility_id": "fac-002",
                "facility_name": "USP d'Agou",
                "facility_type": "USP",
                "region": "TG-PLA",
                "district": "TG-PLA-AGU",
            }
        )
        fac = CanonicalFacility(**payload)
        assert fac.name == "USP d'Agou"
        assert fac.category == "USP"
        assert fac.region_code == "TG-PLA"
        assert fac.district_code == "TG-PLA-AGU"
        assert fac.pyramid_level == 1

    def test_encounter_instantaneous_duration_allowed(self) -> None:
        """Encounter where start == end (0 second triage) is chronologically valid."""
        enc = CanonicalEncounter(
            **valid_encounter_payload(
                start_date="2025-01-15",
                end_date="2025-01-15",
                period_start="2025-01-15T09:00:00Z",
                period_end="2025-01-15T09:00:00Z",
            )
        )
        assert enc.period_start == enc.period_end

    def test_condition_bidirectional_code_alias_sync(self) -> None:
        """code and icd10_code are kept in sync."""
        payload1 = valid_condition_payload()
        payload1.pop("icd10_code")
        payload1["code"] = "A09"
        c1 = CanonicalCondition(**payload1)
        assert c1.icd10_code == "A09"
        assert c1.code == "A09"

    def test_observation_bidirectional_aliases_sync(self) -> None:
        """value_numeric <-> value_quantity, unit <-> value_unit, effective_datetime <-> observation_datetime."""
        payload = valid_observation_payload()
        payload.pop("value_quantity", None)
        payload["value_numeric"] = 120.0
        payload.pop("value_unit", None)
        payload["unit"] = "mm[Hg]"
        payload.pop("observation_datetime", None)
        payload["effective_datetime"] = "2025-01-15T11:00:00Z"

        obs = CanonicalObservation(**payload)
        assert obs.value_quantity == 120.0
        assert obs.value_numeric == 120.0
        assert obs.value_unit == "mm[Hg]"
        assert obs.unit == "mm[Hg]"
        assert obs.observation_datetime is not None

    def test_medication_prescription_and_medication_id_sync(self) -> None:
        """medication_id synched with prescription_id."""
        payload = valid_medication_payload()
        payload.pop("prescription_id")
        payload["medication_id"] = "med-id-synced"
        med = CanonicalMedication(**payload)
        assert med.prescription_id == "med-id-synced"
        assert med.medication_id == "med-id-synced"

    def test_immunization_code_normalization(self) -> None:
        """POLIO normalized to VPO, ROUGEOLE to RR, case-insensitive whitespace stripped."""
        imm1 = CanonicalImmunization(**valid_immunization_payload(vaccine_code=" POLIO "))
        assert imm1.vaccine_code == "VPO"

        imm2 = CanonicalImmunization(**valid_immunization_payload(vaccine_code="rougeole"))
        assert imm2.vaccine_code == "RR"

    def test_immunization_administration_date_auto_derivation(self) -> None:
        """administration_date auto-derived from occurrence_date or administered_date."""
        payload = valid_immunization_payload(
            occurrence_date="2025-02-01",
            administered_date=None,
        )
        imm = CanonicalImmunization(**payload)
        assert imm.administration_date == date(2025, 2, 1)

    def test_base_traceability_null_sentinels_nan_pandas_nat(self) -> None:
        """NaN values for optional fields are converted to None, not crashing."""
        payload = valid_patient_payload(phone_number=float("nan"), created_at=None)
        pat = CanonicalPatient(**payload)
        assert pat.phone_number is None

    def test_content_hash_boundary_character_sets(self) -> None:
        """Strict hex validation: 64 uppercase characters, 64 digits, 64 mixed hex."""
        digits_hash = "0" * 64
        letters_hash = "f" * 64
        mixed_hash = "0123456789abcdef" * 4
        assert (
            CanonicalBaseModel(**base_traceability(content_hash=digits_hash)).content_hash
            == digits_hash
        )
        assert (
            CanonicalBaseModel(**base_traceability(content_hash=letters_hash)).content_hash
            == letters_hash
        )
        assert (
            CanonicalBaseModel(**base_traceability(content_hash=mixed_hash)).content_hash
            == mixed_hash
        )


# ==============================================================================
# SECTION 8: COMPREHENSIVE BRANCH & CONVERSION HARNESS
# ==============================================================================


class TestBranchAndConversionHarness:
    """Exercise remaining validator branches (datetime -> date coercions, properties, dual keys)."""

    def test_facility_properties(self) -> None:
        fac = CanonicalFacility(**valid_facility_payload())
        assert fac.facility_name == fac.name
        assert fac.facility_type == fac.category
        assert fac.region == fac.region_code
        assert fac.district == fac.district_code

    def test_facility_dual_keys_cleanup(self) -> None:
        """When both canonical and alias keys are provided in dict, alias is pruned cleanly."""
        payload = valid_facility_payload()
        payload["facility_name"] = "Extra Name"
        payload["facility_type"] = "CMS"
        payload["region"] = "TG-MAR"
        payload["district"] = "TG-MAR-LAK"
        fac = CanonicalFacility(**payload)
        assert fac.name == "Centre Médico-Social d'Aného"
        assert fac.category == "CMS"

    def test_datetime_to_date_coercion_across_models(self) -> None:
        """Passing datetime instances to date fields should extract .date()."""
        dt_val = datetime(2025, 1, 15, 10, 0, 0, tzinfo=UTC)

        pat = CanonicalPatient(**valid_patient_payload(birth_date=dt_val))
        assert pat.birth_date == date(2025, 1, 15)

        enc = CanonicalEncounter(**valid_encounter_payload(start_date=dt_val, end_date=dt_val))
        assert enc.start_date == date(2025, 1, 15)
        assert enc.end_date == date(2025, 1, 15)

        cond = CanonicalCondition(**valid_condition_payload(onset_date=dt_val))
        assert cond.onset_date == date(2025, 1, 15)

        obs = CanonicalObservation(**valid_observation_payload(effective_date=dt_val))
        assert obs.effective_date == date(2025, 1, 15)

        med = CanonicalMedication(**valid_medication_payload(prescribed_date=dt_val))
        assert med.prescribed_date == date(2025, 1, 15)

        imm = CanonicalImmunization(**valid_immunization_payload(occurrence_date=dt_val))
        assert imm.occurrence_date == date(2025, 1, 15)

        preg = CanonicalPregnancy(**valid_pregnancy_payload(recorded_date=dt_val))
        assert preg.recorded_date == date(2025, 1, 15)

    def test_encounter_period_sync_reverse_direction(self) -> None:
        """When period_start/end are provided without start/end_datetime, they are copied."""
        payload = valid_encounter_payload()
        payload.pop("start_datetime", None)
        payload.pop("end_datetime", None)
        payload["period_start"] = "2025-01-15T08:00:00Z"
        payload["period_end"] = "2025-01-15T09:00:00Z"

        enc = CanonicalEncounter(**payload)
        assert enc.start_datetime == datetime(2025, 1, 15, 8, 0, 0, tzinfo=UTC)
        assert enc.end_datetime == datetime(2025, 1, 15, 9, 0, 0, tzinfo=UTC)

    def test_immunization_administered_date_datetime_and_date_sync(self) -> None:
        """administered_date as datetime or string syncs to administration_date when occurrence_date omitted."""
        dt = datetime(2025, 3, 1, 9, 0, 0, tzinfo=UTC)
        imm1 = CanonicalImmunization(
            **valid_immunization_payload(
                administered_date=dt,
            )
        )
        assert imm1.administration_date == date(2025, 3, 1)

        imm2 = CanonicalImmunization(
            **valid_immunization_payload(
                administered_date="2025-03-02T10:00:00Z",
            )
        )
        assert imm2.administration_date == date(2025, 3, 2)
