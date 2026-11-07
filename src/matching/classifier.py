"""Decision classification and biological sex compatibility enforcement for record linkage.

Provides three-tier Fellegi-Sunter decision partitioning (automatic merge,
manual review queue, distinct non-matches) and strictly enforces the inviolable
zero-fusion constraint between records with incompatible biological sexes (INV-02).
"""

from __future__ import annotations

import logging

import pandas as pd

from src.matching.config import (
    DEFAULT_THRESHOLD_MATCH,
    DEFAULT_THRESHOLD_REVIEW,
)

logger = logging.getLogger(__name__)

__all__ = ["classify_pairs", "enforce_zero_sex_fusion"]


def enforce_zero_sex_fusion(
    predictions_df: pd.DataFrame,
    patients_df: pd.DataFrame,
) -> pd.DataFrame:
    """Filters out any candidate pair with incompatible biological sexes (INV-02).

    Records with opposite biological sexes ('male' vs 'female') or missing/null
    sex values cannot receive positive match probability or enter auto-merge.

    Args:
        predictions_df: Pairwise predictions DataFrame containing at least
            'patient_id_l' and 'patient_id_r'.
        patients_df: Source patient records DataFrame containing 'patient_id'
            and 'gender'.

    Returns:
        pd.DataFrame: Filtered DataFrame containing only sex-compatible pairs.
    """
    if predictions_df.empty:
        return predictions_df.copy()

    if "patient_id_l" not in predictions_df.columns or "patient_id_r" not in predictions_df.columns:
        logger.warning("predictions_df missing 'patient_id_l' or 'patient_id_r'; returning copy.")
        return predictions_df.copy()

    # Build demographic lookup for gender without mutating patients_df
    gender_map: dict[str, str] = {}
    if "patient_id" in patients_df.columns and "gender" in patients_df.columns:
        gender_series = patients_df.set_index("patient_id")["gender"]
        gender_map = gender_series.dropna().to_dict()

    working_df = predictions_df.copy()

    # Determine gender for left record
    if "gender_l" in working_df.columns:
        gender_l = working_df["gender_l"].fillna(working_df["patient_id_l"].map(gender_map))
    else:
        gender_l = working_df["patient_id_l"].map(gender_map)

    # Determine gender for right record
    if "gender_r" in working_df.columns:
        gender_r = working_df["gender_r"].fillna(working_df["patient_id_r"].map(gender_map))
    else:
        gender_r = working_df["patient_id_r"].map(gender_map)

    # Normalised comparison: both must be non-null, non-blank, and strictly identical
    norm_l = gender_l.astype(str).str.strip().str.lower()
    norm_r = gender_r.astype(str).str.strip().str.lower()
    valid_mask = (
        gender_l.notna()
        & gender_r.notna()
        & (norm_l != "")
        & (norm_l != "nan")
        & (norm_l != "none")
        & (norm_r != "")
        & (norm_r != "nan")
        & (norm_r != "none")
    )
    compatible_mask = valid_mask & (norm_l == norm_r)

    incompatible_count = int((~compatible_mask).sum())
    if incompatible_count > 0:
        logger.info(
            "INV-02 Enforcement: %d pair(s) with incompatible sexes excluded from linkage.",
            incompatible_count,
        )
        if "match_probability" in working_df.columns:
            working_df.loc[~compatible_mask, "match_probability"] = 0.0

    # Retain original columns only
    filtered = working_df.loc[compatible_mask, predictions_df.columns].copy()
    return filtered


def classify_pairs(
    predictions_df: pd.DataFrame,
    threshold_match: float = DEFAULT_THRESHOLD_MATCH,
    threshold_review: float = DEFAULT_THRESHOLD_REVIEW,
) -> dict[str, pd.DataFrame]:
    """Partitions pairwise predictions into three decision tiers.

    Tiers:
        - auto_matches: match_probability >= threshold_match (high confidence, automatic merge).
        - review_matches: threshold_review <= match_probability < threshold_match (manual review).
        - distinct_pairs: match_probability < threshold_review or NaN/None (distinct individuals).

    Args:
        predictions_df: Scored pairwise comparisons DataFrame with 'match_probability'.
        threshold_match: High-confidence threshold for automatic merge (default: 0.95).
        threshold_review: Lower threshold for human review queue (default: 0.70).

    Returns:
        dict[str, pd.DataFrame]: Dictionary with keys 'auto_matches', 'review_matches',
        and 'distinct_pairs'.
    """
    if predictions_df.empty or "match_probability" not in predictions_df.columns:
        cols = predictions_df.columns if not predictions_df.empty else []
        return {
            "auto_matches": pd.DataFrame(columns=cols),
            "review_matches": pd.DataFrame(columns=cols),
            "distinct_pairs": pd.DataFrame(columns=cols),
        }

    prob = predictions_df["match_probability"]
    auto_mask = prob.notna() & (prob >= threshold_match)
    review_mask = prob.notna() & (prob >= threshold_review) & (prob < threshold_match)
    distinct_mask = prob.isna() | (prob < threshold_review)

    auto_matches = predictions_df[auto_mask].copy()
    review_matches = predictions_df[review_mask].copy()
    distinct_pairs = predictions_df[distinct_mask].copy()

    logger.debug(
        "Classified %d pairs: %d auto-merge, %d review, %d distinct.",
        len(predictions_df),
        len(auto_matches),
        len(review_matches),
        len(distinct_pairs),
    )

    return {
        "auto_matches": auto_matches,
        "review_matches": review_matches,
        "distinct_pairs": distinct_pairs,
    }
