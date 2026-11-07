"""Deterministic Master Patient Identifier (MPI) derivation using RFC 4122 UUID v5.

Generates stable, canonical master identifiers prefixed with 'TG-MPI-' for each
resolved patient cluster, ensuring cluster permutation invariance and idempotence (INV-03).
"""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Any

from src.matching.config import NAMESPACE_TOGO_MPI

if TYPE_CHECKING:
    import pandas as pd

logger = logging.getLogger(__name__)

__all__ = ["generate_deterministic_mpi_ids"]


def generate_deterministic_mpi_ids(
    clusters_df: pd.DataFrame,
    namespace: uuid.UUID = NAMESPACE_TOGO_MPI,
    id_prefix: str = "TG-MPI-",
) -> dict[Any, str]:
    """Generates deterministic Master Patient Identifiers (MPI IDs) for each cluster.

    For each distinct cluster, determines the canonical seed as the lexicographical
    minimum among all sorted patient IDs in the cluster:
        canonical_seed = min(sorted(cluster_patient_ids))
    Derives an RFC 4122 UUID v5 seeded by 'mpi:{canonical_seed}' within the Togo
    MPI namespace and formats the identifier as 'TG-MPI-{uuid_v5}'.

    This ensures:
        1. Cluster permutation invariance: presentation order does not alter the ID.
        2. Absolute determinism: identical patient clusters always produce the same ID.
        3. Stable singletons: single-patient clusters receive a deterministic ID.

    Args:
        clusters_df: DataFrame containing 'cluster_id' and 'patient_id' columns.
        namespace: UUID namespace (defaults to NAMESPACE_TOGO_MPI).
        id_prefix: String prefix for the formatted identifier (defaults to 'TG-MPI-').

    Returns:
        dict[Any, str]: Mapping from cluster_id to deterministic MPI ID string.
    """
    if clusters_df.empty:
        return {}

    if "cluster_id" not in clusters_df.columns or "patient_id" not in clusters_df.columns:
        logger.warning("clusters_df missing required columns 'cluster_id' or 'patient_id'.")
        return {}

    mpi_map: dict[Any, str] = {}
    grouped = clusters_df.groupby("cluster_id")["patient_id"]

    for cluster_id, pids_series in grouped:
        pids = [str(pid) for pid in pids_series.dropna()]
        if not pids:
            continue
        canonical_seed = min(pids)
        derived_uuid = uuid.uuid5(namespace, f"mpi:{canonical_seed}")
        mpi_map[cluster_id] = f"{id_prefix}{derived_uuid}"

    logger.debug(
        "Generated %d deterministic MPI identifier(s) across %d record(s).",
        len(mpi_map),
        len(clusters_df),
    )
    return mpi_map
