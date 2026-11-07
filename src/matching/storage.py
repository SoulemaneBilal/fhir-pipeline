"""Persistence and lineage tracking for Master Patient Index (MPI) linkage tables.

Generates the 11-column cross-reference lineage table (INV-01 / INV-06),
persists Parquet outputs in the Silver layer, and logs ambiguous pairs
requiring human arbitration to docs/journal/A_VALIDER.md (VAL-004).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from src.matching.config import (
    A_VALIDER_PATH,
    DEFAULT_THRESHOLD_MATCH,
    DEFAULT_THRESHOLD_REVIEW,
    LINKAGE_OUTPUT_PATH,
    NAMESPACE_TOGO_MPI,
)

logger = logging.getLogger(__name__)

__all__ = [
    "LINKAGE_TABLE_COLUMNS",
    "build_linkage_table",
    "record_manual_review_cases",
    "save_linkage_table",
]

# Canonical 11-column schema for patient MPI cross-reference table (INV-01)
LINKAGE_TABLE_COLUMNS: list[str] = [
    "mpi_id",
    "source_patient_id",
    "cluster_id",
    "cluster_size",
    "link_tier",
    "match_probability",
    "match_weight",
    "source_file",
    "source_row",
    "content_hash",
    "linked_at",
]


def build_linkage_table(
    patients_df: pd.DataFrame,
    clusters_df: pd.DataFrame,
    cluster_mpi_map: dict[Any, str],
    pairwise_predictions: pd.DataFrame,
    threshold_match: float = DEFAULT_THRESHOLD_MATCH,
    threshold_review: float = DEFAULT_THRESHOLD_REVIEW,
) -> pd.DataFrame:
    """Constructs the canonical 11-column cross-reference MPI linkage table.

    Maintains complete lineage back to Silver source records without modifying
    or deleting any source patient record (INV-01).

    Columns:
        1. mpi_id: Deterministic Master Patient Identifier (TG-MPI-{uuid_v5}).
        2. source_patient_id: Primary key of patient record in source table.
        3. cluster_id: Numerical or label ID of resolved connected component.
        4. cluster_size: Total count of records sharing this cluster.
        5. link_tier: Decision tier ('automatic_merge', 'distinct_singleton', 'manual_review').
        6. match_probability: Fellegi-Sunter match probability (1.0 for singletons).
        7. match_weight: Fellegi-Sunter log2 match weight (None for singletons).
        8. source_file: Lineage source file (e.g. 'patients.parquet').
        9. source_row: Lineage row index in the source file.
        10. content_hash: Lineage SHA-256 hash of raw patient attributes.
        11. linked_at: UTC ISO timestamp of linkage execution.

    Args:
        patients_df: Immutable source patient records DataFrame.
        clusters_df: Clusters DataFrame from linkage engine ('patient_id', 'cluster_id').
        cluster_mpi_map: Mapping from cluster_id to deterministic 'TG-MPI-...' string.
        pairwise_predictions: Scored candidate pairs from probabilistic engine.
        threshold_match: Cutoff for automatic merge (default: 0.95).
        threshold_review: Cutoff for human review (default: 0.70).

    Returns:
        pd.DataFrame: 11-column cross-reference linkage table.
    """
    if patients_df.empty:
        return pd.DataFrame(columns=LINKAGE_TABLE_COLUMNS)

    now_iso = datetime.now(UTC).isoformat()

    # Precompute cluster assignments and sizes
    patient_to_cluster: dict[Any, Any] = {}
    cluster_counts: dict[Any, int] = {}
    if (
        not clusters_df.empty
        and "patient_id" in clusters_df.columns
        and "cluster_id" in clusters_df.columns
    ):
        patient_to_cluster = dict(
            zip(clusters_df["patient_id"], clusters_df["cluster_id"], strict=False)
        )
        cluster_counts = clusters_df["cluster_id"].value_counts().to_dict()

    # Precompute pairwise match probabilities and weights per patient
    patient_scores: dict[str, tuple[float, float | None, bool]] = {}
    if (
        not pairwise_predictions.empty
        and "patient_id_l" in pairwise_predictions.columns
        and "patient_id_r" in pairwise_predictions.columns
    ):
        prob_col = (
            "match_probability" if "match_probability" in pairwise_predictions.columns else None
        )
        weight_col = "match_weight" if "match_weight" in pairwise_predictions.columns else None

        for _, row in pairwise_predictions.iterrows():
            pid_l = str(row["patient_id_l"])
            pid_r = str(row["patient_id_r"])
            prob = float(row[prob_col]) if prob_col and pd.notna(row[prob_col]) else 0.0
            weight = float(row[weight_col]) if weight_col and pd.notna(row[weight_col]) else None
            is_rev = threshold_review <= prob < threshold_match

            # Update left patient
            if pid_l not in patient_scores or prob > patient_scores[pid_l][0]:
                patient_scores[pid_l] = (prob, weight, is_rev)
            # Update right patient
            if pid_r not in patient_scores or prob > patient_scores[pid_r][0]:
                patient_scores[pid_r] = (prob, weight, is_rev)

    # Build rows aligned 1:1 with patients_df
    records: list[dict[str, Any]] = []
    source_pids = (
        patients_df["patient_id"]
        if "patient_id" in patients_df.columns
        else range(len(patients_df))
    )

    for idx, pid in enumerate(source_pids):
        # Cluster resolution
        cid = patient_to_cluster.get(pid, idx + 1)
        csize = cluster_counts.get(cid, 1)

        # MPI ID resolution
        mpi_id = cluster_mpi_map.get(cid)
        if not mpi_id:
            derived_uuid = uuid.uuid5(NAMESPACE_TOGO_MPI, f"mpi:{pid}")
            mpi_id = f"TG-MPI-{derived_uuid}"

        # Tier and scoring resolution
        if csize > 1:
            link_tier = "automatic_merge"
            score_info = patient_scores.get(str(pid))
            match_prob = score_info[0] if score_info else 1.0
            match_weight = score_info[1] if score_info else None
        else:
            score_info = patient_scores.get(str(pid))
            if score_info and score_info[2]:
                link_tier = "manual_review"
                match_prob = score_info[0]
                match_weight = score_info[1]
            else:
                link_tier = "distinct_singleton"
                match_prob = 1.0
                match_weight = None

        # Lineage attributes
        source_file = (
            patients_df["source_file"].iloc[idx]
            if "source_file" in patients_df.columns
            else "patients.parquet"
        )
        source_row = (
            patients_df["source_row"].iloc[idx] if "source_row" in patients_df.columns else idx + 1
        )
        content_hash = (
            patients_df["content_hash"].iloc[idx] if "content_hash" in patients_df.columns else ""
        )

        records.append(
            {
                "mpi_id": mpi_id,
                "source_patient_id": pid,
                "cluster_id": cid,
                "cluster_size": csize,
                "link_tier": link_tier,
                "match_probability": match_prob,
                "match_weight": match_weight,
                "source_file": source_file,
                "source_row": source_row,
                "content_hash": content_hash,
                "linked_at": now_iso,
            }
        )

    linkage_df = pd.DataFrame(records, columns=LINKAGE_TABLE_COLUMNS)
    return linkage_df


def save_linkage_table(
    linkage_df: pd.DataFrame,
    output_path: str = LINKAGE_OUTPUT_PATH,
) -> None:
    """Persists the 11-column linkage table as a Parquet dataset in the Silver layer.

    Args:
        linkage_df: Linkage table DataFrame generated by build_linkage_table.
        output_path: Target file path (default: data/silver/patient_mpi_linkage.parquet).
    """
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    linkage_df.to_parquet(out_file, index=False)
    logger.info("Saved %d linkage records to %s.", len(linkage_df), out_file)


def record_manual_review_cases(
    review_pairs_df: pd.DataFrame,
    patients_df: pd.DataFrame,
    output_path: str = A_VALIDER_PATH,
) -> int:
    """Appends ambiguous candidate pairs to the human arbitration log docs/journal/A_VALIDER.md.

    Ensures idempotence: pairs already documented in the file are not duplicated,
    preserving exact file line counts across repeated runs (VAL-004).

    Args:
        review_pairs_df: Candidate pairs DataFrame with match_probability in [0.70, 0.95).
        patients_df: Patient records DataFrame for demographic context.
        output_path: Target Markdown document path (default: docs/journal/A_VALIDER.md).

    Returns:
        int: Number of new review cases appended.
    """
    if review_pairs_df.empty:
        logger.debug("No manual review cases to record.")
        return 0

    target = Path(output_path)
    existing_content = target.read_text(encoding="utf-8") if target.exists() else ""

    # Demographic lookup by patient_id
    patient_lookup: dict[str, dict[str, Any]] = {}
    if not patients_df.empty and "patient_id" in patients_df.columns:
        for _, p_row in patients_df.iterrows():
            patient_lookup[str(p_row["patient_id"])] = p_row.to_dict()

    new_rows: list[str] = []
    header_needed = "| ID Patient Gauche | Nom/Prénom Gauche |" not in existing_content

    # Parse existing pairs from markdown to enforce pair-level idempotence (VAL-004)
    existing_pairs: set[frozenset[str]] = set()
    existing_lines = existing_content.splitlines() if existing_content else []
    for line in existing_lines:
        line_clean = line.strip()
        if (
            not line_clean.startswith("|")
            or "---" in line_clean
            or "ID Patient Gauche" in line_clean
        ):
            continue
        parts = [p.strip().strip("`") for p in line_clean.split("|")]
        # Markdown table row: ['', 'pid_l', 'name_l', 'gender_l', 'dob_l', 'pid_r', 'name_r', ...]
        if len(parts) >= 6 and parts[1] and parts[5]:
            existing_pairs.add(frozenset([parts[1], parts[5]]))

    for _, row in review_pairs_df.iterrows():
        pid_l = str(row.get("patient_id_l", "")).strip()
        pid_r = str(row.get("patient_id_r", "")).strip()
        if not pid_l or not pid_r:
            continue

        pair_key = frozenset([pid_l, pid_r])
        # Pair-level idempotence check: skip if pair is already recorded
        if pair_key in existing_pairs:
            continue

        # Secondary line-level co-occurrence check for safety
        already_present = False
        for line in existing_lines:
            if (f"`{pid_l}`" in line and f"`{pid_r}`" in line) or (
                f"| {pid_l} |" in line and f"| {pid_r} |" in line
            ):
                already_present = True
                break
        if already_present:
            existing_pairs.add(pair_key)
            continue

        prob = row.get("match_probability", 0.0)
        weight = row.get("match_weight", 0.0)
        prob_str = str(round(float(prob), 4)) if pd.notna(prob) else "N/A"
        weight_str = str(round(float(weight), 2)) if pd.notna(weight) else "N/A"

        info_l = patient_lookup.get(pid_l, {})
        info_r = patient_lookup.get(pid_r, {})

        name_l = f"{info_l.get('family_name', '')} {info_l.get('given_name', '')}".strip() or "N/A"
        gender_l = str(info_l.get("gender", "N/A"))
        dob_l = str(info_l.get("birth_date", "N/A"))

        name_r = f"{info_r.get('family_name', '')} {info_r.get('given_name', '')}".strip() or "N/A"
        gender_r = str(info_r.get("gender", "N/A"))
        dob_r = str(info_r.get("birth_date", "N/A"))

        new_rows.append(
            f"| `{pid_l}` | {name_l} | {gender_l} | {dob_l} | "
            f"`{pid_r}` | {name_r} | {gender_r} | {dob_r} | "
            f"{prob_str} | {weight_str} | En attente de revue |"
        )
        existing_pairs.add(pair_key)

    if not new_rows:
        logger.debug(
            "All %d candidate review pair(s) already recorded in %s.",
            len(review_pairs_df),
            target,
        )
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    append_text = ""
    if header_needed:
        append_text += (
            "\n\n## Cas de Rapprochement Ambigus à Valider (Étape 8 - Master Patient Index)\n\n"
            "| ID Patient Gauche | Nom/Prénom Gauche | Sexe Gauche | Date Naiss. Gauche | "
            "ID Patient Droit | Nom/Prénom Droit | Sexe Droit | Date Naiss. Droit | "
            "Probabilité | Poids | Statut |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|\n"
        )
    append_text += "\n".join(new_rows) + "\n"

    with open(target, "a", encoding="utf-8") as f:
        f.write(append_text)

    logger.info("Recorded %d new ambiguous review pair(s) to %s.", len(new_rows), target)
    return len(new_rows)
