"""Schémas et structures de données pour le chargement FHIR / OpenHIE et l'export DHIS2 (Étape 14)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class LoadMode(StrEnum):
    """Mode d'acheminement des transactions FHIR (ADR D-06)."""

    OPENHIM = "openhim"
    DIRECT_HAPI = "direct_hapi"


@dataclass(frozen=True)
class LoadConfig:
    """Paramètres de connexion pour le chargeur FHIR / OpenHIE (aucun secret en dur)."""

    mode: LoadMode = LoadMode.OPENHIM
    endpoint: str = "http://localhost:5050/fhir"
    username: str | None = None
    password: str | None = None
    token: str | None = None
    timeout: float = 60.0
    verify_tls: bool = True

    @classmethod
    def from_env(
        cls,
        use_openhim: bool = True,
        endpoint: str | None = None,
    ) -> LoadConfig:
        """Construit `LoadConfig` depuis les options CLI et les variables d'environnement."""
        mode = LoadMode.OPENHIM if use_openhim else LoadMode.DIRECT_HAPI
        if endpoint:
            resolved_endpoint = endpoint.rstrip("/")
        elif use_openhim:
            router_port = os.environ.get("OPENHIM_ROUTER_HTTP_PORT", "5050")
            resolved_endpoint = os.environ.get(
                "OPENHIM_FHIR_ENDPOINT",
                f"http://localhost:{router_port}/fhir",
            ).rstrip("/")
        else:
            resolved_endpoint = os.environ.get(
                "HAPI_FHIR_BASE_URL",
                "http://localhost:8080/fhir",
            ).rstrip("/")

        username = os.environ.get("OPENHIM_CLIENT_ID") if use_openhim else None
        password = os.environ.get("OPENHIM_CLIENT_PASSWORD") if use_openhim else None
        token = (
            os.environ.get("OPENHIM_CLIENT_TOKEN")
            if use_openhim
            else os.environ.get("HAPI_FHIR_AUTH_TOKEN")
        )

        return cls(
            mode=mode,
            endpoint=resolved_endpoint,
            username=username,
            password=password,
            token=token,
        )


@dataclass(frozen=True)
class TransactionAuditEntry:
    """Journal d'une transaction HTTP envoyée à OpenHIM ou HAPI FHIR."""

    phase: str
    bundle_file: str
    http_status: int
    entries_count: int
    succeeded: bool
    duration_ms: float
    error_message: str = ""


@dataclass
class LoadRunSummary:
    """Synthèse complète d'une exécution de chargement OpenHIE / HAPI FHIR."""

    mode: LoadMode
    endpoint: str
    server_reachable: bool
    bundles_sent: int = 0
    bundles_succeeded: int = 0
    bundles_failed: int = 0
    resources_loaded: int = 0
    terminology_resources_loaded: int = 0
    counts_by_phase: dict[str, int] = field(default_factory=dict)
    audit_entries: list[TransactionAuditEntry] = field(default_factory=list)
    audit_log_path: Path | None = None
    dry_run: bool = False


@dataclass
class Dhis2ExportSummary:
    """Synthèse de génération et de validation des exports DHIS2 (JSON + ADX XML)."""

    data_values_count: int
    districts_count: int
    periods_count: int
    indicators_count: int
    json_path: Path
    adx_xml_path: Path
    json_valid: bool
    adx_valid: bool
    push_status: str = "not_pushed"
    push_imported: int = 0
    push_updated: int = 0
