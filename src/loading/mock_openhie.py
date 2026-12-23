"""Applications FastAPI simulées OpenHIE (OpenHIM + HAPI FHIR R4) et DHIS2 pour tests hors-ligne.

Permet d'exécuter les tests d'intégration complets de l'Étape 14 sans dépendance réseau ni
démarrage de conteneurs Docker externes (AGENT.md §7), en reproduisant fidèlement :
- l'authentification obligatoire OpenHIM (rejet HTTP 401 sans identifiants valides) et
  le journal de médiation `/openhim/transactions` ;
- les transactions FHIR R4 idempotentes (`PUT` / `POST`), `GET /metadata`, lecture
  unitaire et recherche (`identifier`, `patient`, `subject`, `gender`, `code`, `type`) ;
- les endpoints DHIS2 `/api/dataValueSets` (JSON) et `/api/adx` (XML).
"""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from src.loading.dhis2_export import validate_adx_xml, validate_dhis2_data_value_sets
from src.security.access_control import enforce_hapi_access_control, record_http_access_audit

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from starlette.responses import Response

    from src.security.access_log import TamperEvidentAccessLogger


def _verify_auth(
    request: Request,
    allowed_users: dict[str, str],
    allowed_tokens: set[str],
) -> str:
    """Valide l'en-tête Authorization Basic ou Bearer, sinon lève HTTP 401."""
    auth_header = request.headers.get("authorization") or ""
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token in allowed_tokens:
            return f"token:{token[:6]}"
        raise HTTPException(status_code=401, detail="Jeton OpenHIM invalide.")

    if auth_header.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            user, pwd = decoded.split(":", 1)
        except Exception as exc:
            raise HTTPException(status_code=401, detail="En-tête Basic malformé.") from exc
        if allowed_users.get(user) == pwd:
            return user
        raise HTTPException(status_code=401, detail="Identifiants OpenHIM refusés.")

    raise HTTPException(
        status_code=401,
        detail="Authentification requise par la passerelle OpenHIM.",
    )


def _resource_matches_query(resource: dict[str, Any], params: dict[str, str]) -> bool:
    """Filtre une ressource FHIR selon les paramètres de recherche courants."""
    for key, val in params.items():
        if key in {"_count", "_offset"}:
            continue
        if key == "gender":
            if resource.get("gender") != val:
                return False
        elif key == "identifier":
            target_val = val.split("|", 1)[-1]
            idents = resource.get("identifier", [])
            if not any(
                isinstance(i, dict) and str(i.get("value") or "") == target_val for i in idents
            ):
                return False
        elif key in {"patient", "subject"}:
            subj = resource.get("subject") or resource.get("patient") or {}
            ref = str(subj.get("reference") or "") if isinstance(subj, dict) else ""
            if ref != val and not ref.endswith(f"/{val}"):
                return False
        elif key == "type":
            types = resource.get("type", [])
            matched = any(
                isinstance(t, dict)
                and any(isinstance(c, dict) and c.get("code") == val for c in t.get("coding", []))
                for t in types
            )
            if not matched:
                return False
        elif key == "code":
            code_obj = resource.get("code", {})
            codings = code_obj.get("coding", []) if isinstance(code_obj, dict) else []
            if not any(isinstance(c, dict) and c.get("code") == val for c in codings):
                return False
    return True


def create_mock_openhie_app(
    allowed_users: dict[str, str] | None = None,
    allowed_tokens: set[str] | None = None,
    *,
    protect_direct_hapi: bool = False,
    hapi_tokens: set[str] | None = None,
    access_logger: TamperEvidentAccessLogger | None = None,
) -> FastAPI:
    """Crée une application FastAPI simulant HAPI FHIR JPA (`/fhir`) derrière OpenHIM (`/openhim/fhir`)."""
    users = (
        dict(allowed_users)
        if allowed_users is not None
        else {"togo-fhir-pipeline": "openhim-dev-secret"}
    )
    tokens = set(allowed_tokens) if allowed_tokens is not None else {"togo-dev-token"}
    direct_tokens = set(hapi_tokens) if hapi_tokens is not None else set(tokens)

    app = FastAPI(title="Mock OpenHIE (OpenHIM + HAPI FHIR R4)")
    store: dict[str, dict[str, dict[str, Any]]] = {}
    openhim_transactions: list[dict[str, Any]] = []
    app.state.store = store
    app.state.openhim_transactions = openhim_transactions
    app.state.access_logger = access_logger

    @app.middleware("http")
    async def _security_and_access_audit_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        is_openhim = path.startswith("/openhim/fhir")
        is_direct_hapi = path.startswith("/fhir")

        if not (is_openhim or is_direct_hapi):
            return await call_next(request)

        channel = "openhim" if is_openhim else "direct_hapi"
        actor = "anonymous"

        if is_direct_hapi and protect_direct_hapi:
            try:
                actor = enforce_hapi_access_control(
                    request,
                    allowed_tokens=direct_tokens,
                    allowed_users=users,
                )
            except HTTPException as exc:
                record_http_access_audit(
                    access_logger,
                    request,
                    actor_id="anonymous",
                    channel=channel,
                    status_code=exc.status_code,
                )
                return JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail},
                )
        elif is_openhim:
            auth_hdr = (request.headers.get("authorization") or "").strip()
            if auth_hdr.startswith("Bearer "):
                actor = f"token:{auth_hdr[7:].strip()[:6]}"
            elif auth_hdr.startswith("Basic "):
                try:
                    dec = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
                    actor = dec.split(":", 1)[0]
                except Exception:
                    actor = "malformed_basic"

        response = await call_next(request)
        record_http_access_audit(
            access_logger,
            request,
            actor_id=actor if response.status_code < 400 else (actor or "anonymous"),
            channel=channel,
            status_code=response.status_code,
        )
        return response

    def _upsert(
        resource_type: str, resource_id: str, payload: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        bucket = store.setdefault(resource_type, {})
        existed = resource_id in bucket
        saved = dict(payload)
        saved["resourceType"] = resource_type
        saved["id"] = resource_id
        bucket[resource_id] = saved
        return (200 if existed else 201), saved

    def _handle_transaction(bundle: dict[str, Any]) -> JSONResponse:
        if bundle.get("resourceType") != "Bundle" or bundle.get("type") != "transaction":
            raise HTTPException(status_code=400, detail="Bundle de type 'transaction' requis.")
        response_entries: list[dict[str, Any]] = []
        for entry in bundle.get("entry", []):
            res = entry.get("resource") if isinstance(entry, dict) else None
            req = entry.get("request") if isinstance(entry, dict) else {}
            if not isinstance(res, dict) or not res.get("resourceType"):
                raise HTTPException(status_code=400, detail="Entrée Bundle sans ressource valide.")
            rt = str(res["resourceType"])
            res_id = str(res.get("id") or "")
            if not res_id and isinstance(req, dict) and "/" in str(req.get("url") or ""):
                res_id = str(req["url"]).split("/", 1)[1]
            if not res_id:
                raise HTTPException(status_code=400, detail="Identifiant de ressource manquant.")
            status_code, _ = _upsert(rt, res_id, res)
            response_entries.append(
                {
                    "response": {
                        "status": "200 OK" if status_code == 200 else "201 Created",
                        "location": f"{rt}/{res_id}",
                    }
                }
            )
        return JSONResponse(
            status_code=200,
            content={
                "resourceType": "Bundle",
                "type": "transaction-response",
                "entry": response_entries,
            },
        )

    def _capability_statement() -> dict[str, Any]:
        return {
            "resourceType": "CapabilityStatement",
            "status": "active",
            "fhirVersion": "4.0.1",
            "format": ["json", "application/fhir+json"],
            "software": {"name": "Mock HAPI FHIR JPA R4 (Togo OpenHIE)"},
        }

    # --- Routes directes HAPI FHIR (`/fhir`) ---

    @app.get("/fhir/metadata")
    async def hapi_metadata() -> dict[str, Any]:
        return _capability_statement()

    @app.post("/fhir")
    async def hapi_transaction(request: Request) -> JSONResponse:
        return _handle_transaction(await request.json())

    @app.put("/fhir/{resource_type}/{resource_id}")
    async def hapi_put(resource_type: str, resource_id: str, request: Request) -> JSONResponse:
        status_code, saved = _upsert(resource_type, resource_id, await request.json())
        return JSONResponse(status_code=status_code, content=saved)

    @app.get("/fhir/{resource_type}/{resource_id}")
    async def hapi_read(resource_type: str, resource_id: str) -> dict[str, Any]:
        res = store.get(resource_type, {}).get(resource_id)
        if res is None:
            raise HTTPException(
                status_code=404, detail=f"{resource_type}/{resource_id} introuvable"
            )
        return res

    @app.get("/fhir/{resource_type}")
    async def hapi_search(resource_type: str, request: Request) -> dict[str, Any]:
        params = dict(request.query_params)
        candidates = list(store.get(resource_type, {}).values())
        matched = [r for r in candidates if _resource_matches_query(r, params)]
        limit = int(params.get("_count", len(matched))) if matched else 0
        sliced = matched[:limit] if "_count" in params else matched
        return {
            "resourceType": "Bundle",
            "type": "searchset",
            "total": len(matched),
            "entry": [{"resource": r} for r in sliced],
        }

    # --- Routes médiées par OpenHIM (`/openhim/fhir`) avec auth 401 + journal de médiation ---

    @app.get("/openhim/transactions")
    async def list_openhim_transactions() -> list[dict[str, Any]]:
        return openhim_transactions

    @app.get("/openhim/fhir/metadata")
    async def openhim_metadata(request: Request) -> dict[str, Any]:
        client_id = _verify_auth(request, users, tokens)
        openhim_transactions.append(
            {"client": client_id, "method": "GET", "path": "/fhir/metadata", "status": 200}
        )
        return _capability_statement()

    @app.post("/openhim/fhir")
    async def openhim_transaction(request: Request) -> JSONResponse:
        client_id = _verify_auth(request, users, tokens)
        resp = _handle_transaction(await request.json())
        openhim_transactions.append(
            {"client": client_id, "method": "POST", "path": "/fhir", "status": resp.status_code}
        )
        return resp

    @app.put("/openhim/fhir/{resource_type}/{resource_id}")
    async def openhim_put(resource_type: str, resource_id: str, request: Request) -> JSONResponse:
        client_id = _verify_auth(request, users, tokens)
        status_code, saved = _upsert(resource_type, resource_id, await request.json())
        openhim_transactions.append(
            {
                "client": client_id,
                "method": "PUT",
                "path": f"/fhir/{resource_type}/{resource_id}",
                "status": status_code,
            }
        )
        return JSONResponse(status_code=status_code, content=saved)

    @app.get("/openhim/fhir/{resource_type}/{resource_id}")
    async def openhim_read(
        resource_type: str, resource_id: str, request: Request
    ) -> dict[str, Any]:
        client_id = _verify_auth(request, users, tokens)
        res = store.get(resource_type, {}).get(resource_id)
        if res is None:
            raise HTTPException(
                status_code=404, detail=f"{resource_type}/{resource_id} introuvable"
            )
        openhim_transactions.append(
            {
                "client": client_id,
                "method": "GET",
                "path": f"/fhir/{resource_type}/{resource_id}",
                "status": 200,
            }
        )
        return res

    @app.get("/openhim/fhir/{resource_type}")
    async def openhim_search(resource_type: str, request: Request) -> dict[str, Any]:
        client_id = _verify_auth(request, users, tokens)
        result = await hapi_search(resource_type, request)
        openhim_transactions.append(
            {
                "client": client_id,
                "method": "GET",
                "path": f"/fhir/{resource_type}",
                "status": 200,
            }
        )
        return result

    return app


def create_mock_dhis2_app(
    allowed_users: dict[str, str] | None = None,
) -> FastAPI:
    """Crée un mock FastAPI d'API DHIS2 (`/api/dataValueSets` JSON et `/api/adx` XML)."""
    users = dict(allowed_users) if allowed_users is not None else {"dhis2-bot": "dhis2-dev-secret"}
    app = FastAPI(title="Mock API DHIS2 (dataValueSets & ADX)")
    values_store: dict[tuple[str, str, str], str] = {}
    app.state.values_store = values_store

    @app.post("/api/dataValueSets")
    async def ingest_data_value_sets(request: Request) -> dict[str, Any]:
        _verify_auth(request, users, set())
        payload = await request.json()
        ok, errs = validate_dhis2_data_value_sets(payload)
        if not ok:
            raise HTTPException(status_code=400, detail="; ".join(errs[:5]))

        imported = 0
        updated = 0
        for item in payload["dataValues"]:
            key = (str(item["orgUnit"]), str(item["period"]), str(item["dataElement"]))
            if key in values_store:
                updated += 1
            else:
                imported += 1
            values_store[key] = str(item["value"])

        return {
            "responseType": "ImportSummary",
            "status": "SUCCESS",
            "importCount": {
                "imported": imported,
                "updated": updated,
                "ignored": 0,
                "deleted": 0,
            },
        }

    @app.post("/api/adx")
    async def ingest_adx(request: Request) -> dict[str, Any]:
        _verify_auth(request, users, set())
        xml_text = (await request.body()).decode("utf-8")
        ok, errs = validate_adx_xml(xml_text)
        if not ok:
            raise HTTPException(status_code=400, detail="; ".join(errs[:5]))
        return {
            "responseType": "ImportSummary",
            "status": "SUCCESS",
            "format": "ADX",
        }

    return app
