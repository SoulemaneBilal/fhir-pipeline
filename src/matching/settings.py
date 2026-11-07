"""Splink 5 settings configuration adapted to Togo healthcare demographics.

Defines blocking rules and Fellegi-Sunter comparisons for deduplication
and record linkage over the Silver patient dataset.
"""

from typing import Literal

from splink import SettingsCreator, block_on
from splink import comparison_level_library as cll
from splink import comparison_library as cl

from src.matching.config import DEFAULT_THRESHOLD_MATCH

__all__ = ["cll", "create_togo_mpi_settings"]


def create_togo_mpi_settings(
    threshold_match_probability: float = DEFAULT_THRESHOLD_MATCH,
    unique_id_column_name: str = "patient_id",
    link_type: Literal["dedupe_only", "link_only", "link_and_dedupe"] = "dedupe_only",
    retain_matching_columns: bool = True,
) -> SettingsCreator:
    """Builds Splink 5 SettingsCreator with Togo demographic blocking rules and comparisons.

    Args:
        threshold_match_probability: Baseline probability threshold for positive matches.
        unique_id_column_name: Primary key column in the patient dataframe (default: 'patient_id').
        link_type: Deduplication or linkage mode ('dedupe_only' for intra-table deduplication).
        retain_matching_columns: Whether to keep original input columns in prediction output.

    Returns:
        Configured Splink 5 SettingsCreator.
    """
    _ = threshold_match_probability  # Retained for API compatibility across pipeline milestones

    blocking_rules = [
        block_on("address_region_code", "birth_date"),
        block_on("given_name", "birth_date"),
        block_on("phone_number"),
        block_on("gender", "birth_date"),
    ]

    comparisons = [
        cl.ExactMatch("gender"),
        cl.LevenshteinAtThresholds("family_name", [1, 2]),
        cl.LevenshteinAtThresholds("given_name", [1, 2]),
        cl.DateOfBirthComparison("birth_date", input_is_string=True),
        cl.ExactMatch("address_region_code"),
        cl.ExactMatch("phone_number"),
    ]

    return SettingsCreator(
        link_type=link_type,
        unique_id_column_name=unique_id_column_name,
        blocking_rules_to_generate_predictions=blocking_rules,
        comparisons=comparisons,
        retain_matching_columns=retain_matching_columns,
    )
