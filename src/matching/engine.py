"""Probabilistic record linkage execution engine using Splink 5 on DuckDB.

Performs parameter calibration (u-probabilities, expectation-maximisation),
pairwise prediction with decision thresholds, strict biological sex compatibility
enforcement (inviolable zero-fusion constraint), and connected components clustering.
"""

import logging

import pandas as pd
from splink import DuckDBAPI, Linker, SettingsCreator, block_on

from src.matching.config import (
    DEFAULT_THRESHOLD_MATCH,
    DEFAULT_THRESHOLD_REVIEW,
)
from src.matching.settings import create_togo_mpi_settings

logger = logging.getLogger(__name__)

__all__ = ["run_linkage"]

# Core demographic columns expected by Togo MPI settings
_REQUIRED_COLUMNS: tuple[str, ...] = (
    "gender",
    "family_name",
    "given_name",
    "birth_date",
    "address_region_code",
    "phone_number",
)


def run_linkage(
    patients_df: pd.DataFrame,
    threshold_match: float = DEFAULT_THRESHOLD_MATCH,
    threshold_review: float = DEFAULT_THRESHOLD_REVIEW,
    settings: SettingsCreator | None = None,
    unique_id_col: str = "patient_id",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Executes Splink 5 probabilistic record linkage and clustering on patient records.

    Args:
        patients_df: Patient records DataFrame (Silver layer).
        threshold_match: Upper probability threshold for automatic merging (default: 0.95).
        threshold_review: Lower probability threshold for manual review queue (default: 0.70).
        settings: Optional custom Splink 5 SettingsCreator instance.
        unique_id_col: Name of the primary key column (default: 'patient_id').

    Returns:
        tuple[pd.DataFrame, pd.DataFrame]:
            - pairwise_predictions: Scored pairwise comparisons meeting threshold_review,
              strictly filtered against incompatible sexes.
            - clusters_df: Connected components clusters containing patient records with
              their resolved 'cluster_id'.
    """
    if patients_df.empty:
        logger.warning("Empty patients DataFrame passed to run_linkage.")
        empty_preds = pd.DataFrame(
            columns=[
                "match_weight",
                "match_probability",
                f"{unique_id_col}_l",
                f"{unique_id_col}_r",
                "gender_l",
                "gender_r",
            ]
        )
        empty_clusters = pd.DataFrame(columns=["cluster_id", unique_id_col])
        return empty_preds, empty_clusters

    if len(patients_df) == 1:
        logger.info("Single-record DataFrame passed to run_linkage; clustering as singleton.")
        empty_preds = pd.DataFrame(
            columns=[
                "match_weight",
                "match_probability",
                f"{unique_id_col}_l",
                f"{unique_id_col}_r",
                "gender_l",
                "gender_r",
            ]
        )
        single_cluster_df = patients_df.copy()
        single_cluster_df.insert(0, "cluster_id", patients_df[unique_id_col].iloc[0])
        return empty_preds, single_cluster_df

    # Ensure required demographic columns exist so DuckDB SQL queries succeed
    working_df = patients_df.copy()
    for col in _REQUIRED_COLUMNS:
        if col not in working_df.columns:
            working_df[col] = None

    # Initialize DuckDB backend and register source table
    db_api = DuckDBAPI()
    splink_df = db_api.register(working_df, table_name="patients")

    # Build settings if not provided
    if settings is None:
        settings = create_togo_mpi_settings(
            threshold_match_probability=threshold_match,
            unique_id_column_name=unique_id_col,
        )

    linker = Linker(splink_df, settings)

    # 1. Calibrate model prior: probability two random records match
    logger.info("Estimating probability two random records match using phone number block.")
    try:
        linker.training.estimate_probability_two_random_records_match(
            [block_on("phone_number")], recall=0.9
        )
    except Exception as exc:
        logger.warning(
            "Could not estimate probability two random records match from phone_number: %s",
            exc,
        )

    # In small cohorts or when deterministic rules find 0 matches, probability may be 0.0 or invalid,
    # which leads to math domain error in log2(prior). Fallback to standard prior.
    if (
        linker._settings_obj._probability_two_random_records_match <= 0.0
        or linker._settings_obj._probability_two_random_records_match >= 1.0
    ):
        linker._settings_obj._probability_two_random_records_match = 0.0001

    # 2. Estimate u-probabilities using random sampling
    logger.info("Estimating u probabilities with 100,000 random pairs.")
    try:
        linker.training.estimate_u_using_random_sampling(max_pairs=100000)
    except Exception as exc:
        logger.warning("Could not estimate u-probabilities using random sampling: %s", exc)

    # 3. Parameter estimation via Expectation-Maximisation
    logger.info("Estimating parameters via Expectation-Maximisation on birth_date.")
    try:
        linker.training.estimate_parameters_using_expectation_maximisation(block_on("birth_date"))
    except Exception as exc:
        logger.warning("EM parameter estimation on birth_date failed or skipped: %s", exc)

    logger.info("Estimating parameters via Expectation-Maximisation on phone_number.")
    try:
        linker.training.estimate_parameters_using_expectation_maximisation(block_on("phone_number"))
    except Exception as exc:
        logger.warning("EM parameter estimation on phone_number failed or skipped: %s", exc)

    # Safeguard prior probability before prediction
    if (
        linker._settings_obj._probability_two_random_records_match <= 0.0
        or linker._settings_obj._probability_two_random_records_match >= 1.0
    ):
        linker._settings_obj._probability_two_random_records_match = 0.0001

    # 4. Generate pairwise predictions down to threshold_review
    logger.info(
        "Generating pairwise predictions with review threshold %f.",
        threshold_review,
    )
    predictions = linker.inference.predict(threshold_match_probability=threshold_review)
    pairwise_predictions = predictions.as_pandas_dataframe()

    # 5. CRITICAL INVIOLABLE CHECK: Filter out incompatible biological sexes (INV-02)
    if (
        not pairwise_predictions.empty
        and "gender_l" in pairwise_predictions.columns
        and "gender_r" in pairwise_predictions.columns
    ):
        incompatible_sex = (
            (pairwise_predictions["gender_l"] != pairwise_predictions["gender_r"])
            | pairwise_predictions["gender_l"].isna()
            | pairwise_predictions["gender_r"].isna()
        )
        if incompatible_sex.any():
            count_incompatible = int(incompatible_sex.sum())
            logger.warning(
                "CRITICAL INVIOLABLE RULE INV-02: %d pair(s) with incompatible sexes detected. "
                "Forcing match_probability = 0.0 and removing from linkage graph.",
                count_incompatible,
            )
            pairwise_predictions.loc[incompatible_sex, "match_probability"] = 0.0
            pairwise_predictions = pairwise_predictions[~incompatible_sex].copy()

    # 6. Connected components clustering at threshold_match
    logger.info(
        "Clustering pairwise predictions with match threshold %f.",
        threshold_match,
    )
    filtered_splink_df = db_api.register(pairwise_predictions, table_name="filtered_predictions")
    clusters = linker.clustering.cluster_pairwise_predictions_at_threshold(
        filtered_splink_df, threshold_match_probability=threshold_match
    )
    clusters_df = clusters.as_pandas_dataframe()

    logger.info(
        "Linkage complete: %d prediction pair(s), %d distinct cluster(s) resolved across %d patient records.",
        len(pairwise_predictions),
        clusters_df["cluster_id"].nunique() if "cluster_id" in clusters_df.columns else 0,
        len(clusters_df),
    )

    return pairwise_predictions, clusters_df
