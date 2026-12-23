"""Schémas Pydantic v2 pour l'analyse de secrets, l'audit d'environnement et le journal d'accès (Étape 19)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class SecretFinding(BaseModel):
    """Alerte unitaire détectée par l'analyseur statique de secrets (extrait masqué)."""

    model_config = ConfigDict(extra="forbid")

    file_path: str
    line_number: int
    rule_id: str
    severity: str
    description: str
    redacted_snippet: str


class SecretScanReport(BaseModel):
    """Rapport consolidé d'analyse de secrets sur le dépôt."""

    model_config = ConfigDict(extra="forbid")

    scanned_at: str
    target_path: str
    files_scanned: int
    findings_count: int
    passed: bool
    findings: list[SecretFinding] = Field(default_factory=list)


class EnvSecurityCheckResult(BaseModel):
    """Résultat de la vérification de conformité sécurité des variables d'environnement."""

    model_config = ConfigDict(extra="forbid")

    environment: str
    passed: bool
    checked_variables: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AccessAuditEvent(BaseModel):
    """Entrée unitaire du journal d'accès structuré chaîné SHA-256 (type IHE ATNA)."""

    model_config = ConfigDict(extra="forbid")

    timestamp: str
    event_type: str
    actor_id: str
    channel: str
    http_method: str
    resource_path: str
    status_code: int
    outcome: str
    client_ip: str
    prev_hash: str
    entry_hash: str


class AccessLogVerificationResult(BaseModel):
    """Résultat de la vérification cryptographique de la chaîne du journal d'accès."""

    model_config = ConfigDict(extra="forbid")

    log_path: str
    entries_checked: int
    valid: bool
    broken_at_line: int | None = None
    reason: str | None = None
