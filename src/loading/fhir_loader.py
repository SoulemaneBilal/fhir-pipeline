"""Chargeur transactionnel FHIR R4 ordonné (OpenHIE : TS -> FR -> CR/MPI -> SHR -> Agrégats)."""

from __future__ import annotations

import base64
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from src.loading.schemas import (
    LoadConfig,
    LoadRunSummary,
    TransactionAuditEntry,
)

logger = logging.getLogger(__name__)

DEFAULT_VALIDATED_DIR: Path = Path("data/gold/fhir/validated")
DEFAULT_TERMINOLOGY_DIR: Path = Path("terminology")
DEFAULT_IG_RESOURCES_DIR: Path = Path("ig/fsh-generated/resources")

_PHASE_BY_RESOURCE_TYPE: dict[str, tuple[int, str]] = {
    "CodeSystem": (0, "terminology_service"),
    "ValueSet": (0, "terminology_service"),
    "ConceptMap": (0, "terminology_service"),
    "Organization": (1, "facility_registry"),
    "Location": (1, "facility_registry"),
    "Patient": (2, "client_registry"),
    "Encounter": (3, "shared_health_record"),
    "Condition": (3, "shared_health_record"),
    "Observation": (3, "shared_health_record"),
    "Procedure": (3, "shared_health_record"),
    "MedicationRequest": (3, "shared_health_record"),
    "Immunization": (3, "shared_health_record"),
    "MeasureReport": (4, "measure_reports"),
}


def classify_bundle_openhie_phase(bundle_data: dict[str, Any]) -> tuple[int, str]:
    """Détermine la phase OpenHIE prioritaire d'un Transaction Bundle selon ses ressources."""
    entries = bundle_data.get("entry")
    if not isinstance(entries, list) or not entries:
        return (9, "other")

    best_rank = 9
    best_name = "other"
    for entry in entries:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if not isinstance(res, dict):
            continue
        rt = str(res.get("resourceType") or "")
        rank, name = _PHASE_BY_RESOURCE_TYPE.get(rt, (9, "other"))
        if rank < best_rank:
            best_rank = rank
            best_name = name
    return best_rank, best_name


def _build_request_headers(config: LoadConfig) -> dict[str, str]:
    """Construit les en-têtes FHIR JSON + authentification OpenHIM ou HAPI protégé."""
    import os

    headers: dict[str, str] = {
        "Content-Type": "application/fhir+json",
        "Accept": "application/fhir+json",
    }
    if config.token:
        headers["Authorization"] = f"Bearer {config.token}"
    elif config.username and config.password is not None:
        raw = f"{config.username}:{config.password}".encode()
        encoded = base64.b64encode(raw).decode("ascii")
        headers["Authorization"] = f"Basic {encoded}"
    elif os.environ.get("ENVIRONMENT", "").strip().lower() == "production":
        raise ValueError(
            "Accès FHIR non authentifié interdit en ENVIRONMENT=production "
            "(configurer OPENHIM_CLIENT_PASSWORD ou HAPI_FHIR_AUTH_TOKEN)."
        )
    return headers


def _collect_terminology_files(
    terminology_dir: Path,
    ig_dir: Path,
) -> list[tuple[Path, dict[str, Any]]]:
    """Collecte de façon déterministe CodeSystems, ValueSets et ConceptMaps pour le Service Terminologique."""
    items: list[tuple[int, str, Path, dict[str, Any]]] = []
    seen_keys: set[tuple[str, str]] = set()
    type_order = {"CodeSystem": 0, "ValueSet": 1, "ConceptMap": 2}

    candidate_dirs = [
        Path(ig_dir),
        Path(terminology_dir) / "valuesets",
        Path(terminology_dir) / "conceptmaps",
    ]
    for folder in candidate_dirs:
        if not folder.exists():
            continue
        for json_file in sorted(folder.glob("*.json")):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            rt = str(data.get("resourceType") or "")
            res_id = str(data.get("id") or "")
            if rt not in type_order or not res_id:
                continue
            key = (rt, res_id)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            items.append((type_order[rt], res_id, json_file, data))

    items.sort(key=lambda t: (t[0], t[1]))
    return [(path, data) for _, _, path, data in items]


class FhirTransactionLoader:
    """Chargeur transactionnel FHIR R4 compatible OpenHIM (ADR D-06) et HAPI FHIR direct."""

    def __init__(
        self,
        config: LoadConfig,
        client: httpx.Client | None = None,
    ) -> None:
        self.config = config
        self._external_client = client
        self._headers = _build_request_headers(config)

    def _get_client(self) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        return httpx.Client(
            verify=self.config.verify_tls,
            timeout=self.config.timeout,
        )

    def check_server_health(self) -> tuple[bool, str]:
        """Vérifie la joignabilité du serveur FHIR via `GET /metadata` (CapabilityStatement R4)."""
        http_client = self._get_client()
        should_close = self._external_client is None
        try:
            resp = http_client.get(
                f"{self.config.endpoint}/metadata",
                headers=self._headers,
            )
            if resp.status_code == 200:
                payload = resp.json()
                fhir_ver = str(payload.get("fhirVersion") or "unknown")
                return True, f"HTTP 200 (FHIR {fhir_ver})"
            return False, f"HTTP {resp.status_code}"
        except (httpx.HTTPError, ValueError) as exc:
            return False, str(exc)
        finally:
            if should_close:
                http_client.close()

    def read_resource(self, resource_type: str, resource_id: str) -> httpx.Response:
        """Lit une ressource individuelle (`GET /{resourceType}/{id}`)."""
        http_client = self._get_client()
        should_close = self._external_client is None
        try:
            return http_client.get(
                f"{self.config.endpoint}/{resource_type}/{resource_id}",
                headers=self._headers,
            )
        finally:
            if should_close:
                http_client.close()

    def search_resources(
        self,
        resource_type: str,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Exécute une recherche FHIR (`GET /{resourceType}?...`)."""
        http_client = self._get_client()
        should_close = self._external_client is None
        try:
            return http_client.get(
                f"{self.config.endpoint}/{resource_type}",
                params=params or {},
                headers=self._headers,
            )
        finally:
            if should_close:
                http_client.close()

    def load_all(
        self,
        validated_dir: Path = DEFAULT_VALIDATED_DIR,
        terminology_dir: Path = DEFAULT_TERMINOLOGY_DIR,
        ig_dir: Path = DEFAULT_IG_RESOURCES_DIR,
        include_terminology: bool = True,
        include_measure_reports: bool = True,
        audit_log_path: Path | None = None,
        dry_run: bool = False,
    ) -> LoadRunSummary:
        """Charge les 4 composants OpenHIE dans l'ordre topologique strict (TS -> FR -> CR -> SHR).

        Args:
            validated_dir: Répertoire des Bundles validés (Étape 13).
            terminology_dir: Répertoire contenant `valuesets/` et `conceptmaps/`.
            ig_dir: Répertoire des `CodeSystem-*.json` / `ValueSet-*.json` compilés.
            include_terminology: Si True, charge le Service Terminologique en phase 0.
            include_measure_reports: Si True, charge également les Bundles `MeasureReport`.
            audit_log_path: Chemin optionnel pour persister le journal d'audit JSON.
            dry_run: Simule la séquence de chargement sans effectuer d'appels HTTP d'écriture.

        Returns:
            Instance de `LoadRunSummary`.
        """
        summary = LoadRunSummary(
            mode=self.config.mode,
            endpoint=self.config.endpoint,
            server_reachable=True,
            dry_run=dry_run,
        )

        # Découverte et tri des Bundles par phase OpenHIE
        val_path = Path(validated_dir)
        bundle_items: list[tuple[int, str, str, dict[str, Any]]] = []
        sub_dirs = [val_path / "bundles"]
        if include_measure_reports:
            sub_dirs.append(val_path / "measure_reports")

        for sub in sub_dirs:
            if not sub.exists():
                continue
            for bfile in sorted(sub.glob("*.json")):
                rel_name = f"{sub.name}/{bfile.name}"
                data = json.loads(bfile.read_text(encoding="utf-8"))
                phase_rank, phase_name = classify_bundle_openhie_phase(data)
                bundle_items.append((phase_rank, rel_name, phase_name, data))

        bundle_items.sort(key=lambda x: (x[0], x[1]))

        term_items = (
            _collect_terminology_files(terminology_dir, ig_dir) if include_terminology else []
        )

        if dry_run:
            summary.terminology_resources_loaded = len(term_items)
            summary.bundles_sent = len(bundle_items)
            summary.bundles_succeeded = len(bundle_items)
            if term_items:
                summary.counts_by_phase["terminology_service"] = len(term_items)
            for _, _, phase_name, data in bundle_items:
                n_entries = len(data.get("entry", []))
                summary.resources_loaded += n_entries
                summary.counts_by_phase[phase_name] = (
                    summary.counts_by_phase.get(phase_name, 0) + n_entries
                )
            return summary

        http_client = self._get_client()
        should_close = self._external_client is None
        try:
            # 1. Phase 0 : Service Terminologique (PUT idempotent par ressource)
            for json_path, term_res in term_items:
                rt = str(term_res["resourceType"])
                res_id = str(term_res["id"])
                t0 = time.perf_counter()
                try:
                    resp = http_client.put(
                        f"{self.config.endpoint}/{rt}/{res_id}",
                        json=term_res,
                        headers=self._headers,
                    )
                    dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    ok = resp.status_code in (200, 201)
                    summary.audit_entries.append(
                        TransactionAuditEntry(
                            phase="terminology_service",
                            bundle_file=json_path.name,
                            http_status=resp.status_code,
                            entries_count=1,
                            succeeded=ok,
                            duration_ms=dur_ms,
                            error_message="" if ok else resp.text[:300],
                        )
                    )
                    if ok:
                        summary.terminology_resources_loaded += 1
                        summary.counts_by_phase["terminology_service"] = (
                            summary.counts_by_phase.get("terminology_service", 0) + 1
                        )
                    else:
                        summary.bundles_failed += 1
                except httpx.HTTPError as exc:
                    summary.server_reachable = False
                    summary.bundles_failed += 1
                    summary.audit_entries.append(
                        TransactionAuditEntry(
                            phase="terminology_service",
                            bundle_file=json_path.name,
                            http_status=0,
                            entries_count=1,
                            succeeded=False,
                            duration_ms=0.0,
                            error_message=str(exc),
                        )
                    )
                    return summary

            # 2. Phases 1 à 4 : Registre des Formations -> Registre Client -> SHR -> MeasureReports
            for _, rel_name, phase_name, bundle_data in bundle_items:
                n_entries = len(bundle_data.get("entry", []))
                summary.bundles_sent += 1
                t0 = time.perf_counter()
                try:
                    resp = http_client.post(
                        self.config.endpoint,
                        json=bundle_data,
                        headers=self._headers,
                    )
                    dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    ok = resp.status_code in (200, 201)
                    summary.audit_entries.append(
                        TransactionAuditEntry(
                            phase=phase_name,
                            bundle_file=rel_name,
                            http_status=resp.status_code,
                            entries_count=n_entries,
                            succeeded=ok,
                            duration_ms=dur_ms,
                            error_message="" if ok else resp.text[:300],
                        )
                    )
                    if ok:
                        summary.bundles_succeeded += 1
                        summary.resources_loaded += n_entries
                        summary.counts_by_phase[phase_name] = (
                            summary.counts_by_phase.get(phase_name, 0) + n_entries
                        )
                    else:
                        summary.bundles_failed += 1
                except httpx.HTTPError as exc:
                    summary.server_reachable = False
                    summary.bundles_failed += 1
                    summary.audit_entries.append(
                        TransactionAuditEntry(
                            phase=phase_name,
                            bundle_file=rel_name,
                            http_status=0,
                            entries_count=n_entries,
                            succeeded=False,
                            duration_ms=0.0,
                            error_message=str(exc),
                        )
                    )
                    break
        finally:
            if should_close:
                http_client.close()

        if audit_log_path is not None:
            log_path = Path(audit_log_path)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_payload = {
                "mode": summary.mode.value,
                "endpoint": summary.endpoint,
                "server_reachable": summary.server_reachable,
                "bundles_sent": summary.bundles_sent,
                "bundles_succeeded": summary.bundles_succeeded,
                "bundles_failed": summary.bundles_failed,
                "resources_loaded": summary.resources_loaded,
                "terminology_resources_loaded": summary.terminology_resources_loaded,
                "counts_by_phase": summary.counts_by_phase,
                "transactions": [
                    {
                        "phase": e.phase,
                        "bundle_file": e.bundle_file,
                        "http_status": e.http_status,
                        "entries_count": e.entries_count,
                        "succeeded": e.succeeded,
                        "duration_ms": e.duration_ms,
                        "error_message": e.error_message,
                    }
                    for e in summary.audit_entries
                ],
            }
            log_path.write_text(
                json.dumps(log_payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            summary.audit_log_path = log_path

        return summary
