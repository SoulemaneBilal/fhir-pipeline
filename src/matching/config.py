"""Configuration constants and paths for the Master Patient Index (MPI) linkage model.

Defines decision thresholds, RFC 4122 namespace UUID, and canonical file paths.
"""

from uuid import NAMESPACE_DNS, UUID, uuid5

# Decision classification thresholds (Fellegi-Sunter model)
DEFAULT_THRESHOLD_MATCH: float = 0.95
DEFAULT_THRESHOLD_REVIEW: float = 0.70

# RFC 4122 UUID v5 namespace for deterministic Master Patient Identifiers (Togo MPI)
NAMESPACE_TOGO_MPI: UUID = uuid5(NAMESPACE_DNS, "interop-sante.gouv.tg")

# Canonical data and documentation paths
SILVER_PATIENTS_PATH: str = "data/silver/patients.parquet"
LINKAGE_OUTPUT_PATH: str = "data/silver/patient_mpi_linkage.parquet"
ALTERATIONS_LOG_PATH: str = "data/degraded/alterations_log.parquet"
A_VALIDER_PATH: str = "docs/journal/A_VALIDER.md"
JOURNAL_PATH: str = "docs/journal/JOURNAL.md"
