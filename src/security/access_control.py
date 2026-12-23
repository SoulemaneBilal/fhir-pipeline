"""Contrôle d'accès HTTP et protection de l'entrepôt HAPI FHIR R4 (Étape 19).

Fournit la vérification d'authentification Bearer / Basic pour protéger les routes
`/fhir` contre tout accès anonyme non autorisé (HTTP 401 / 403) et inscrit chaque
requête (autorisée ou rejetée) dans le journal d'audit chaîné SHA-256.
"""

from __future__ import annotations

import base64
import hmac
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request

if TYPE_CHECKING:
    from src.security.access_log import TamperEvidentAccessLogger


def classify_fhir_event_type(method: str, path: str, has_query: bool) -> str:
    """Déduit le type d'événement d'audit ATNA-like à partir de la requête FHIR."""
    m = method.upper()
    clean = path.rstrip("/")
    if m == "POST" and (clean.endswith("/fhir") or clean == ""):
        return "FHIR_TRANSACTION"
    if m in {"PUT", "POST", "PATCH", "DELETE"}:
        return "FHIR_WRITE"
    if clean.endswith("/metadata"):
        return "FHIR_CAPABILITY"
    if has_query or clean.count("/") <= 2:
        return "FHIR_SEARCH"
    return "FHIR_READ"


def enforce_hapi_access_control(
    request: Request,
    *,
    allowed_tokens: set[str],
    allowed_users: dict[str, str],
) -> str:
    """Vérifie l'en-tête Authorization sur HAPI FHIR protégé (401 si absent, 403 si invalide)."""
    auth_header = (request.headers.get("authorization") or "").strip()
    if not auth_header:
        raise HTTPException(
            status_code=401,
            detail="Accès HAPI FHIR protégé : en-tête Authorization requis.",
        )

    if auth_header.startswith("Bearer "):
        candidate = auth_header[7:].strip()
        for valid_tok in allowed_tokens:
            if valid_tok and hmac.compare_digest(candidate, valid_tok):
                return f"bearer:{candidate[:6]}"
        raise HTTPException(
            status_code=403,
            detail="Accès HAPI FHIR refusé : jeton Bearer invalide.",
        )

    if auth_header.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            user, pwd = decoded.split(":", 1)
        except Exception as exc:
            raise HTTPException(
                status_code=401,
                detail="En-tête Authorization Basic malformé.",
            ) from exc
        expected_pwd = allowed_users.get(user)
        if expected_pwd is not None and hmac.compare_digest(pwd, expected_pwd):
            return user
        raise HTTPException(
            status_code=403,
            detail="Accès HAPI FHIR refusé : identifiants invalides.",
        )

    raise HTTPException(
        status_code=401,
        detail="Schéma d'authentification non supporté (attendu : Bearer ou Basic).",
    )


def record_http_access_audit(
    access_logger: TamperEvidentAccessLogger | None,
    request: Request,
    *,
    actor_id: str,
    channel: str,
    status_code: int,
) -> None:
    """Enregistre une requête HTTP FHIR (succès ou rejet) dans le journal chaîné."""
    if access_logger is None:
        return

    full_path = request.url.path
    if request.url.query:
        full_path = f"{full_path}?{request.url.query}"

    if status_code in {401, 403}:
        event_type = "AUTH_FAILURE"
        outcome = "DENIED"
    elif status_code >= 400:
        event_type = classify_fhir_event_type(
            request.method, request.url.path, bool(request.url.query)
        )
        outcome = "ERROR"
    else:
        event_type = classify_fhir_event_type(
            request.method, request.url.path, bool(request.url.query)
        )
        outcome = "SUCCESS"

    client_ip = request.client.host if request.client is not None else "127.0.0.1"
    access_logger.log_event(
        event_type=event_type,
        actor_id=actor_id,
        channel=channel,
        http_method=request.method,
        resource_path=full_path,
        status_code=status_code,
        outcome=outcome,
        client_ip=client_ip,
    )
