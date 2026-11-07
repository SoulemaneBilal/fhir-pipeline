"""Module de déduplication et rapprochement d'identités (Master Patient Index).

Implémente le modèle probabiliste de Fellegi-Sunter via Splink 5 (backend DuckDB)
adapté à l'onomastique et aux contraintes démographiques togolaises,
la génération d'identifiants déterministes (UUID v5), le stockage de la table
de correspondance et le moteur d'évaluation face à la vérité terrain.
"""

from src.matching import (
    classifier,
    config,
    engine,
    evaluation,
    mpi,
    settings,
    storage,
)
from src.matching.classifier import (
    classify_pairs,
    enforce_zero_sex_fusion,
)
from src.matching.config import (
    A_VALIDER_PATH,
    ALTERATIONS_LOG_PATH,
    DEFAULT_THRESHOLD_MATCH,
    DEFAULT_THRESHOLD_REVIEW,
    JOURNAL_PATH,
    LINKAGE_OUTPUT_PATH,
    NAMESPACE_TOGO_MPI,
    SILVER_PATIENTS_PATH,
)
from src.matching.engine import run_linkage
from src.matching.evaluation import (
    EvaluationMetrics,
    evaluate_linkage_against_ground_truth,
)
from src.matching.mpi import generate_deterministic_mpi_ids
from src.matching.settings import create_togo_mpi_settings
from src.matching.storage import (
    LINKAGE_TABLE_COLUMNS,
    build_linkage_table,
    record_manual_review_cases,
    save_linkage_table,
)

__all__ = [
    "A_VALIDER_PATH",
    "ALTERATIONS_LOG_PATH",
    "DEFAULT_THRESHOLD_MATCH",
    "DEFAULT_THRESHOLD_REVIEW",
    "EvaluationMetrics",
    "JOURNAL_PATH",
    "LINKAGE_OUTPUT_PATH",
    "LINKAGE_TABLE_COLUMNS",
    "NAMESPACE_TOGO_MPI",
    "SILVER_PATIENTS_PATH",
    "build_linkage_table",
    "classifier",
    "classify_pairs",
    "config",
    "create_togo_mpi_settings",
    "enforce_zero_sex_fusion",
    "engine",
    "evaluate_linkage_against_ground_truth",
    "evaluation",
    "generate_deterministic_mpi_ids",
    "mpi",
    "record_manual_review_cases",
    "run_linkage",
    "save_linkage_table",
    "settings",
    "storage",
]
