"""Module de nettoyage et de normalisation déclarative vers la couche Silver (Étape 7).

Standardisation des dates ISO 8601, patronymes togolais, unités UCUM,
abréviations cliniques, réconciliation géographique floue avec référentiel national,
et conversion des sentinelles vers pd.NA / None avec journalisation d'audit unitaire.
"""

from __future__ import annotations

from src.cleaning.audit import (
    AuditLogger,
    CleaningAuditLogger,
)
from src.cleaning.catalog import (
    CleaningRulesCatalog,
    load_catalog,
    load_rules_catalog,
)
from src.cleaning.engine import (
    CleaningEngine,
    SilverCleaningEngine,
)
from src.cleaning.quarantine import (
    ERR_CORRUPT_RECORD,
    ERR_DATE_MALFORMED,
    ERR_MISSING_PRIMARY_KEY,
    ERR_SCHEMA_VIOLATION,
    QuarantineManager,
    SilverQuarantine,
)
from src.cleaning.rules.clinical import (
    normalize_clinical_label,
)
from src.cleaning.rules.dates import (
    clean_date,
    normalize_approximate_age,
    normalize_date,
    parse_approximate_age,
)
from src.cleaning.rules.facilities import (
    FacilityMatcher,
    get_facility_matcher,
    match_facility,
)
from src.cleaning.rules.names import (
    normalize_name,
    repair_mojibake,
    repair_name_inversion,
)
from src.cleaning.rules.sentinels import (
    clean_sentinel,
    is_sentinel,
)
from src.cleaning.rules.units import (
    convert_glycemia,
    normalize_decimal_comma,
    normalize_unit,
)
from src.cleaning.schemas import (
    CLEANING_AUDIT_LOG_SCHEMA,
    SILVER_QUARANTINE_SCHEMA,
    CleaningAuditRecord,
    CleaningConfig,
    CleaningRuleConfig,
    CleaningSummary,
    QuarantineRecord,
    RuleResult,
)

__all__ = [
    "AuditLogger",
    "CLEANING_AUDIT_LOG_SCHEMA",
    "CleaningAuditLogger",
    "CleaningAuditRecord",
    "CleaningConfig",
    "CleaningEngine",
    "CleaningRuleConfig",
    "CleaningRulesCatalog",
    "CleaningSummary",
    "ERR_CORRUPT_RECORD",
    "ERR_DATE_MALFORMED",
    "ERR_MISSING_PRIMARY_KEY",
    "ERR_SCHEMA_VIOLATION",
    "FacilityMatcher",
    "QuarantineManager",
    "QuarantineRecord",
    "RuleResult",
    "SILVER_QUARANTINE_SCHEMA",
    "SilverCleaningEngine",
    "SilverQuarantine",
    "clean_date",
    "clean_sentinel",
    "convert_glycemia",
    "get_facility_matcher",
    "is_sentinel",
    "load_catalog",
    "load_rules_catalog",
    "match_facility",
    "normalize_approximate_age",
    "normalize_clinical_label",
    "normalize_date",
    "normalize_decimal_comma",
    "normalize_name",
    "normalize_unit",
    "parse_approximate_age",
    "repair_mojibake",
    "repair_name_inversion",
]
