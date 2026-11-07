"""Evaluation engine for record linkage against synthetic ground-truth duplicates.

Calculates confusion matrix metrics (TP, FP, FN, TN), precision, recall, and F1-score
by confronting linkage predictions with known injected duplicates in alterations_log.parquet
(RULE-DUPL-001).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.matching.config import (
    ALTERATIONS_LOG_PATH,
    DEFAULT_THRESHOLD_MATCH,
)

logger = logging.getLogger(__name__)

__all__ = ["EvaluationMetrics", "evaluate_linkage_against_ground_truth"]


@dataclass
class EvaluationMetrics:
    """Confusion matrix and classification performance metrics for record linkage."""

    tp: int
    fp: int
    fn: int
    tn: int
    precision: float
    recall: float
    f1_score: float
    ground_truth_duplicates: int
    detected_duplicates: int


def evaluate_linkage_against_ground_truth(
    predicted_pairs_df: pd.DataFrame,
    alterations_log_path: str = ALTERATIONS_LOG_PATH,
    threshold_match: float = DEFAULT_THRESHOLD_MATCH,
) -> EvaluationMetrics:
    """Evaluates linkage predictions against known ground-truth duplicates (RULE-DUPL-001).

    Extracts synthetic duplicate pairs from alterations_log.parquet, where:
        original_value = source patient ID
        row_id = duplicated patient ID

    Compares against candidate pairs where match_probability >= threshold_match.

    Args:
        predicted_pairs_df: Pairwise predictions DataFrame with 'patient_id_l',
            'patient_id_r', and optional 'match_probability'.
        alterations_log_path: Path to alterations_log.parquet.
        threshold_match: Cutoff probability for positive match decision (default: 0.95).

    Returns:
        EvaluationMetrics: Performance metrics and confusion matrix counts.
    """
    alt_file = Path(alterations_log_path)
    if not alt_file.exists():
        logger.error("Alterations log file %s not found.", alterations_log_path)
        return EvaluationMetrics(
            tp=0,
            fp=0,
            fn=0,
            tn=0,
            precision=0.0,
            recall=0.0,
            f1_score=0.0,
            ground_truth_duplicates=0,
            detected_duplicates=0,
        )

    alt_df = pd.read_parquet(alt_file)

    # Filter for duplicate generation rule RULE-DUPL-001 on patients
    dupl_mask = alt_df["rule_id"] == "RULE-DUPL-001"
    if "table_name" in alt_df.columns:
        dupl_mask = dupl_mask & (alt_df["table_name"] == "patients")

    dupl_df = alt_df[dupl_mask]

    # Extract ground truth pairs as canonical unordered sets
    gt_pairs: set[frozenset[str]] = {
        frozenset([str(row["original_value"]), str(row["row_id"])])
        for _, row in dupl_df.iterrows()
        if pd.notna(row.get("original_value")) and pd.notna(row.get("row_id"))
    }
    ground_truth_count = len(gt_pairs)

    # Extract predicted pairs
    pred_pairs: set[frozenset[str]] = set()
    non_matched_pairs: set[frozenset[str]] = set()

    if (
        not predicted_pairs_df.empty
        and "patient_id_l" in predicted_pairs_df.columns
        and "patient_id_r" in predicted_pairs_df.columns
    ):
        if "match_probability" in predicted_pairs_df.columns:
            matched_df = predicted_pairs_df[
                predicted_pairs_df["match_probability"] >= threshold_match
            ]
            non_matched_df = predicted_pairs_df[
                predicted_pairs_df["match_probability"] < threshold_match
            ]
        else:
            matched_df = predicted_pairs_df
            non_matched_df = pd.DataFrame()

        for _, row in matched_df.iterrows():
            pred_pairs.add(frozenset([str(row["patient_id_l"]), str(row["patient_id_r"])]))

        for _, row in non_matched_df.iterrows():
            non_matched_pairs.add(frozenset([str(row["patient_id_l"]), str(row["patient_id_r"])]))

    # Confusion matrix calculations
    tp_pairs = pred_pairs.intersection(gt_pairs)
    fp_pairs = pred_pairs - gt_pairs
    fn_pairs = gt_pairs - pred_pairs
    tn_pairs = non_matched_pairs - gt_pairs

    tp = len(tp_pairs)
    fp = len(fp_pairs)
    fn = len(fn_pairs)
    tn = len(tn_pairs)
    detected_duplicates = len(pred_pairs)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1_score = 2.0 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    logger.info(
        "Evaluation against ground truth: TP=%d, FP=%d, FN=%d, TN=%d | Precision=%.4f, Recall=%.4f, F1=%.4f",
        tp,
        fp,
        fn,
        tn,
        precision,
        recall,
        f1_score,
    )

    return EvaluationMetrics(
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        precision=precision,
        recall=recall,
        f1_score=f1_score,
        ground_truth_duplicates=ground_truth_count,
        detected_duplicates=detected_duplicates,
    )
