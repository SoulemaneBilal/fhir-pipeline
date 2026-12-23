"""Package de sécurité, d'analyse de secrets et de journalisation d'accès (Étape 19)."""

from __future__ import annotations

from src.security.access_control import (
    classify_fhir_event_type,
    enforce_hapi_access_control,
    record_http_access_audit,
)
from src.security.access_log import (
    DEFAULT_ACCESS_LOG_PATH,
    GENESIS_PREV_HASH,
    TamperEvidentAccessLogger,
    sanitize_resource_path,
    verify_access_log_chain,
)
from src.security.env_guard import validate_security_environment
from src.security.schemas import (
    AccessAuditEvent,
    AccessLogVerificationResult,
    EnvSecurityCheckResult,
    SecretFinding,
    SecretScanReport,
)
from src.security.secret_scanner import scan_repository_secrets

__all__ = [
    "DEFAULT_ACCESS_LOG_PATH",
    "GENESIS_PREV_HASH",
    "AccessAuditEvent",
    "AccessLogVerificationResult",
    "EnvSecurityCheckResult",
    "SecretFinding",
    "SecretScanReport",
    "TamperEvidentAccessLogger",
    "classify_fhir_event_type",
    "enforce_hapi_access_control",
    "record_http_access_audit",
    "sanitize_resource_path",
    "scan_repository_secrets",
    "validate_security_environment",
    "verify_access_log_chain",
]
