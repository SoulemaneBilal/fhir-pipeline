"""Contrats de schémas stricts Pandera pour les 10 tables analytiques IA (Étape 17).

Valide rigoureusement (`strict=True`) les 6 tables OMOP pseudonymisées ainsi que les
4 tables dénormalisées d'apprentissage (séparation explicite features vs targets).
"""

from __future__ import annotations

import pandera.pandas as pa

PSEUDO_ID_REGEX: str = r"^[0-9a-f]{32}$"
YEAR_MONTH_REGEX: str = r"^\d{4}-(0[1-9]|1[0-2])$"
QUARTER_REGEX: str = r"^\d{4}-Q[1-4]$"

ALLOWED_GENDERS: tuple[str, ...] = ("M", "F")
ALLOWED_AGE_GROUPS: tuple[str, ...] = ("0-4", "5-14", "15-24", "25-49", "50-64", "65+")
ALLOWED_REGIONS: tuple[str, ...] = (
    "TG-LOM",
    "TG-MAR",
    "TG-PLA",
    "TG-CEN",
    "TG-KAR",
    "TG-SAV",
    "UNKNOWN",
)
ALLOWED_FACILITY_LEVELS: tuple[str, ...] = ("CHU", "CHR", "CMS", "USP", "UNKNOWN")
ALLOWED_CONDITION_GROUPS: tuple[str, ...] = (
    "Malaria",
    "IRA",
    "Diarrhea",
    "HTA",
    "Maternal",
    "Diabetes",
    "TB",
    "HIV",
    "Malnutrition",
    "Other",
)


def _pseudo_id_col(*, nullable: bool = False, unique: bool = False) -> pa.Column:
    return pa.Column(
        str,
        checks=pa.Check.str_matches(PSEUDO_ID_REGEX),
        nullable=nullable,
        unique=unique,
    )


def _binary_col() -> pa.Column:
    return pa.Column(
        int,
        checks=pa.Check.isin([0, 1]),
        nullable=False,
    )


# ------------------------------------------------------------------------------
# 1. Contrats Pandera pour les 6 tables OMOP pseudonymisées (Parquet par table)
# ------------------------------------------------------------------------------

PERSON_PSEUDO_SCHEMA = pa.DataFrameSchema(
    columns={
        "patient_pseudo_id": _pseudo_id_col(unique=True),
        "gender_concept_id": pa.Column(int, checks=pa.Check.isin([8507, 8532]), nullable=False),
        "gender_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_GENDERS), nullable=False),
        "age_group": pa.Column(str, checks=pa.Check.isin(ALLOWED_AGE_GROUPS), nullable=False),
        "health_region_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_REGIONS), nullable=False),
        "primary_facility_level": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_FACILITY_LEVELS), nullable=False
        ),
    },
    strict=True,
    name="person_pseudo",
)

VISIT_PSEUDO_SCHEMA = pa.DataFrameSchema(
    columns={
        "visit_pseudo_id": _pseudo_id_col(unique=True),
        "patient_pseudo_id": _pseudo_id_col(),
        "visit_concept_id": pa.Column(
            int, checks=pa.Check.isin([9201, 9202, 9203]), nullable=False
        ),
        "event_year_month": pa.Column(
            str, checks=pa.Check.str_matches(YEAR_MONTH_REGEX), nullable=False
        ),
        "event_quarter": pa.Column(str, checks=pa.Check.str_matches(QUARTER_REGEX), nullable=False),
        "length_of_stay_days": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "facility_level": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_FACILITY_LEVELS), nullable=False
        ),
        "health_region_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_REGIONS), nullable=False),
    },
    strict=True,
    name="visit_occurrence_pseudo",
)

CONDITION_PSEUDO_SCHEMA = pa.DataFrameSchema(
    columns={
        "condition_pseudo_id": _pseudo_id_col(unique=True),
        "patient_pseudo_id": _pseudo_id_col(),
        "visit_pseudo_id": _pseudo_id_col(nullable=True),
        "condition_concept_id": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "condition_group": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_CONDITION_GROUPS), nullable=False
        ),
        "event_year_month": pa.Column(
            str, checks=pa.Check.str_matches(YEAR_MONTH_REGEX), nullable=False
        ),
        "event_quarter": pa.Column(str, checks=pa.Check.str_matches(QUARTER_REGEX), nullable=False),
    },
    strict=True,
    name="condition_occurrence_pseudo",
)

MEASUREMENT_PSEUDO_SCHEMA = pa.DataFrameSchema(
    columns={
        "measurement_pseudo_id": _pseudo_id_col(unique=True),
        "patient_pseudo_id": _pseudo_id_col(),
        "visit_pseudo_id": _pseudo_id_col(nullable=True),
        "measurement_concept_id": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "measurement_loinc_code": pa.Column(str, nullable=False),
        "value_as_number": pa.Column(float, nullable=True),
        "value_as_concept_id": pa.Column(float, nullable=True),
        "unit_source_value": pa.Column(str, nullable=True),
        "event_year_month": pa.Column(
            str, checks=pa.Check.str_matches(YEAR_MONTH_REGEX), nullable=False
        ),
    },
    strict=True,
    name="measurement_pseudo",
)

DRUG_PSEUDO_SCHEMA = pa.DataFrameSchema(
    columns={
        "drug_pseudo_id": _pseudo_id_col(unique=True),
        "patient_pseudo_id": _pseudo_id_col(),
        "visit_pseudo_id": _pseudo_id_col(nullable=True),
        "drug_concept_id": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "drug_type_concept_id": pa.Column(int, checks=pa.Check.gt(0), nullable=False),
        "is_vaccine": _binary_col(),
        "event_year_month": pa.Column(
            str, checks=pa.Check.str_matches(YEAR_MONTH_REGEX), nullable=False
        ),
    },
    strict=True,
    name="drug_exposure_pseudo",
)

PROCEDURE_PSEUDO_SCHEMA = pa.DataFrameSchema(
    columns={
        "procedure_pseudo_id": _pseudo_id_col(unique=True),
        "patient_pseudo_id": _pseudo_id_col(),
        "visit_pseudo_id": _pseudo_id_col(nullable=True),
        "procedure_concept_id": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "event_year_month": pa.Column(
            str, checks=pa.Check.str_matches(YEAR_MONTH_REGEX), nullable=False
        ),
    },
    strict=True,
    name="procedure_occurrence_pseudo",
)


# ------------------------------------------------------------------------------
# 2. Contrats Pandera pour les 4 tables ML dénormalisées (Features vs Targets)
# ------------------------------------------------------------------------------

VISIT_FEATURES_SCHEMA = pa.DataFrameSchema(
    columns={
        "visit_pseudo_id": _pseudo_id_col(unique=True),
        "patient_pseudo_id": _pseudo_id_col(),
        "gender_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_GENDERS), nullable=False),
        "age_group": pa.Column(str, checks=pa.Check.isin(ALLOWED_AGE_GROUPS), nullable=False),
        "health_region_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_REGIONS), nullable=False),
        "facility_level": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_FACILITY_LEVELS), nullable=False
        ),
        "event_year_month": pa.Column(
            str, checks=pa.Check.str_matches(YEAR_MONTH_REGEX), nullable=False
        ),
        "event_quarter": pa.Column(str, checks=pa.Check.str_matches(QUARTER_REGEX), nullable=False),
        "length_of_stay_days": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "temp_cel_mean": pa.Column(float, checks=pa.Check.in_range(34.0, 43.0), nullable=True),
        "sbp_mmhg_mean": pa.Column(float, checks=pa.Check.in_range(50.0, 250.0), nullable=True),
        "dbp_mmhg_mean": pa.Column(float, checks=pa.Check.in_range(30.0, 160.0), nullable=True),
        "resp_rate_mean": pa.Column(float, checks=pa.Check.in_range(8.0, 80.0), nullable=True),
        "fasting_glucose_gl_mean": pa.Column(
            float, checks=pa.Check.in_range(0.3, 6.0), nullable=True
        ),
        "gestational_age_wk_mean": pa.Column(
            float, checks=pa.Check.in_range(4.0, 44.0), nullable=True
        ),
        "muac_mm_mean": pa.Column(float, checks=pa.Check.in_range(60.0, 350.0), nullable=True),
        "rdt_malaria_positive": _binary_col(),
        "hiv_test_positive": _binary_col(),
        "genexpert_detected": _binary_col(),
        "drug_count": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "vaccine_count": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "procedure_count": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "has_fever_ge_38_5": _binary_col(),
        "has_hypertension_bp": _binary_col(),
        "prior_visit_count": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
    },
    strict=True,
    name="visit_features",
)

VISIT_TARGETS_SCHEMA = pa.DataFrameSchema(
    columns={
        "visit_pseudo_id": _pseudo_id_col(unique=True),
        "target_hospitalized": _binary_col(),
        "target_malaria": _binary_col(),
        "target_ira": _binary_col(),
        "target_primary_condition_group": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_CONDITION_GROUPS), nullable=False
        ),
    },
    strict=True,
    name="visit_targets",
)

PATIENT_FEATURES_SCHEMA = pa.DataFrameSchema(
    columns={
        "patient_pseudo_id": _pseudo_id_col(unique=True),
        "gender_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_GENDERS), nullable=False),
        "age_group": pa.Column(str, checks=pa.Check.isin(ALLOWED_AGE_GROUPS), nullable=False),
        "health_region_code": pa.Column(str, checks=pa.Check.isin(ALLOWED_REGIONS), nullable=False),
        "primary_facility_level": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_FACILITY_LEVELS), nullable=False
        ),
        "total_visits": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "inpatient_visits": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "outpatient_visits": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "total_measurements": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "total_drugs": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "total_vaccines": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "total_procedures": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "mean_temp_cel": pa.Column(float, checks=pa.Check.in_range(34.0, 43.0), nullable=True),
        "max_temp_cel": pa.Column(float, checks=pa.Check.in_range(34.0, 43.0), nullable=True),
        "mean_sbp_mmhg": pa.Column(float, checks=pa.Check.in_range(50.0, 250.0), nullable=True),
        "mean_dbp_mmhg": pa.Column(float, checks=pa.Check.in_range(30.0, 160.0), nullable=True),
        "mean_resp_rate": pa.Column(float, checks=pa.Check.in_range(8.0, 80.0), nullable=True),
        "mean_fasting_glucose_gl": pa.Column(
            float, checks=pa.Check.in_range(0.3, 6.0), nullable=True
        ),
        "ever_rdt_malaria_positive": _binary_col(),
        "ever_hiv_positive": _binary_col(),
        "ever_genexpert_detected": _binary_col(),
    },
    strict=True,
    name="patient_features",
)

PATIENT_TARGETS_SCHEMA = pa.DataFrameSchema(
    columns={
        "patient_pseudo_id": _pseudo_id_col(unique=True),
        "target_any_hospitalization": _binary_col(),
        "target_chronic_ncd": _binary_col(),
        "target_infectious_burden": _binary_col(),
        "target_poly_visit": _binary_col(),
    },
    strict=True,
    name="patient_targets",
)

ALL_AI_PANDERA_SCHEMAS: dict[str, pa.DataFrameSchema] = {
    "person_pseudo": PERSON_PSEUDO_SCHEMA,
    "visit_occurrence_pseudo": VISIT_PSEUDO_SCHEMA,
    "condition_occurrence_pseudo": CONDITION_PSEUDO_SCHEMA,
    "measurement_pseudo": MEASUREMENT_PSEUDO_SCHEMA,
    "drug_exposure_pseudo": DRUG_PSEUDO_SCHEMA,
    "procedure_occurrence_pseudo": PROCEDURE_PSEUDO_SCHEMA,
    "visit_features": VISIT_FEATURES_SCHEMA,
    "visit_targets": VISIT_TARGETS_SCHEMA,
    "patient_features": PATIENT_FEATURES_SCHEMA,
    "patient_targets": PATIENT_TARGETS_SCHEMA,
}
