"""Journal d'audit d'accès structuré NDJSON à chaînage cryptographique SHA-256 (Étape 19).

Inspiré du profil IHE ATNA (Audit Trail and Node Authentication) :
- enregistre chaque lecture, recherche, transaction FHIR et échec d'authentification ;
- masque automatiquement les identifiants patients et paramètres nominatifs dans les URLs ;
- n'écrit jamais de mot de passe ni d'en-tête `Authorization` ;
- chaîne chaque entrée par `sha256(prev_hash + canonical_payload)` afin de rendre toute
  altération ou suppression de ligne immédiatement détectable.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.security.schemas import AccessAuditEvent, AccessLogVerificationResult

DEFAULT_ACCESS_LOG_PATH: Path = Path("logs/access_audit.jsonl")
GENESIS_PREV_HASH: str = "0" * 64

_SENSITIVE_QUERY_KEYS: frozenset[str] = frozenset(
    {
        "identifier",
        "name",
        "family",
        "given",
        "telecom",
        "phone",
        "email",
        "birthdate",
        "address",
        "patient.identifier",
        "subject.identifier",
        "token",
        "access_token",
        "password",
        "secret",
        "api_key",
    }
)


def sanitize_resource_path(raw_path: str) -> str:
    """Masque les paramètres nominatifs ou secrets dans le chemin/query string journalisé."""
    if not raw_path:
        return "/"
    parts = urlsplit(raw_path)
    if not parts.query:
        return parts.path or "/"

    sanitized_pairs: list[tuple[str, str]] = []
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        if k.strip().lower() in _SENSITIVE_QUERY_KEYS:
            sanitized_pairs.append((k, "[REDACTED]"))
        else:
            sanitized_pairs.append((k, v))

    new_query = urlencode(sanitized_pairs)
    return urlunsplit(("", "", parts.path or "/", new_query, ""))


def _compute_entry_hash(payload_without_hash: dict[str, object]) -> str:
    canonical = json.dumps(payload_without_hash, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TamperEvidentAccessLogger:
    """Journaliseur d'accès append-only avec chaînage SHA-256."""

    def __init__(self, log_path: Path = DEFAULT_ACCESS_LOG_PATH) -> None:
        self.log_path = Path(log_path)

    def _read_last_hash(self) -> str:
        if not self.log_path.exists():
            return GENESIS_PREV_HASH
        last_non_empty = ""
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last_non_empty = line.strip()
        if not last_non_empty:
            return GENESIS_PREV_HASH
        data = json.loads(last_non_empty)
        return str(data.get("entry_hash") or GENESIS_PREV_HASH)

    def log_event(
        self,
        *,
        event_type: str,
        actor_id: str,
        channel: str,
        http_method: str,
        resource_path: str,
        status_code: int,
        outcome: str,
        client_ip: str = "127.0.0.1",
        timestamp_override: str | None = None,
    ) -> AccessAuditEvent:
        """Inscrit un événement d'accès dans le journal chaîné NDJSON."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        prev_hash = self._read_last_hash()
        ts = timestamp_override or datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        safe_path = sanitize_resource_path(resource_path)
        safe_actor = (
            (actor_id or "anonymous").split(":", 1)[0][:64]
            if "Basic " in (actor_id or "")
            else (actor_id or "anonymous")[:64]
        )

        base_payload: dict[str, object] = {
            "actor_id": safe_actor,
            "channel": channel,
            "client_ip": client_ip,
            "event_type": event_type,
            "http_method": http_method.upper(),
            "outcome": outcome,
            "prev_hash": prev_hash,
            "resource_path": safe_path,
            "status_code": int(status_code),
            "timestamp": ts,
        }
        entry_hash = _compute_entry_hash(base_payload)

        event = AccessAuditEvent(
            timestamp=ts,
            event_type=event_type,
            actor_id=safe_actor,
            channel=channel,
            http_method=http_method.upper(),
            resource_path=safe_path,
            status_code=int(status_code),
            outcome=outcome,
            client_ip=client_ip,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )

        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event.model_dump(mode="json"), ensure_ascii=False) + "\n")

        return event


def verify_access_log_chain(
    log_path: Path = DEFAULT_ACCESS_LOG_PATH,
    *,
    create_if_missing: bool = False,
) -> AccessLogVerificationResult:
    """Vérifie l'intégrité cryptographique complète de la chaîne SHA-256 du journal d'accès."""
    path = Path(log_path)
    if not path.exists():
        if create_if_missing:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
            return AccessLogVerificationResult(
                log_path=str(path),
                entries_checked=0,
                valid=True,
            )
        return AccessLogVerificationResult(
            log_path=str(path),
            entries_checked=0,
            valid=False,
            reason=f"Journal d'accès introuvable : {path}",
        )

    expected_prev = GENESIS_PREV_HASH
    checked = 0

    with path.open("r", encoding="utf-8") as fh:
        for idx, raw_line in enumerate(fh, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except json.JSONDecodeError as exc:
                return AccessLogVerificationResult(
                    log_path=str(path),
                    entries_checked=checked,
                    valid=False,
                    broken_at_line=idx,
                    reason=f"JSON invalide à la ligne {idx} : {exc}",
                )

            actual_prev = str(rec.get("prev_hash") or "")
            if actual_prev != expected_prev:
                return AccessLogVerificationResult(
                    log_path=str(path),
                    entries_checked=checked,
                    valid=False,
                    broken_at_line=idx,
                    reason=f"Rupture de chaînage prev_hash à la ligne {idx}.",
                )

            base_payload: dict[str, object] = {
                "actor_id": rec.get("actor_id"),
                "channel": rec.get("channel"),
                "client_ip": rec.get("client_ip"),
                "event_type": rec.get("event_type"),
                "http_method": rec.get("http_method"),
                "outcome": rec.get("outcome"),
                "prev_hash": rec.get("prev_hash"),
                "resource_path": rec.get("resource_path"),
                "status_code": rec.get("status_code"),
                "timestamp": rec.get("timestamp"),
            }
            recomputed = _compute_entry_hash(base_payload)
            actual_hash = str(rec.get("entry_hash") or "")
            if recomputed != actual_hash:
                return AccessLogVerificationResult(
                    log_path=str(path),
                    entries_checked=checked,
                    valid=False,
                    broken_at_line=idx,
                    reason=f"Empreinte SHA-256 altérée à la ligne {idx}.",
                )

            expected_prev = actual_hash
            checked += 1

    return AccessLogVerificationResult(
        log_path=str(path),
        entries_checked=checked,
        valid=True,
    )
