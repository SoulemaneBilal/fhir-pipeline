"""Provisionnement déclaratif de la passerelle OpenHIM Core (clients et canaux FHIR)."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_OPENHIM_CHANNEL_PATH: Path = Path("docker/openhim/openhim-channel-fhir.json")
DEFAULT_OPENHIM_CLIENT_PATH: Path = Path("docker/openhim/openhim-client-pipeline.json")


def compute_openhim_sha512_hash(password: str, salt: str) -> str:
    """Calcule le hachage SHA-512 salé au format attendu par OpenHIM Core (`sha512(salt + password)`)."""
    return hashlib.sha512(f"{salt}{password}".encode()).hexdigest()


def build_openhim_auth_headers(
    username: str,
    password: str,
    salt: str,
    ts_iso: str,
    auth_salt: str | None = None,
) -> dict[str, str]:
    """Construit les en-têtes d'authentification SHA-512 salée de l'API OpenHIM Core."""
    pass_hash = compute_openhim_sha512_hash(password, salt)
    nonce = auth_salt or secrets.token_hex(16)
    token = hashlib.sha512(f"{pass_hash}{nonce}{ts_iso}".encode()).hexdigest()
    return {
        "auth-username": username,
        "auth-ts": ts_iso,
        "auth-salt": nonce,
        "auth-token": token,
    }


def load_openhim_channel_definition(
    channel_path: Path = DEFAULT_OPENHIM_CHANNEL_PATH,
) -> dict[str, Any]:
    """Charge et valide minimalement la définition JSON du canal FHIR OpenHIM."""
    data = json.loads(Path(channel_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "urlPattern" not in data or "routes" not in data:
        raise ValueError(f"Définition de canal OpenHIM invalide : {channel_path}")
    return data


def load_openhim_client_definition(
    client_path: Path = DEFAULT_OPENHIM_CLIENT_PATH,
    client_password: str | None = None,
) -> dict[str, Any]:
    """Charge la définition du client OpenHIM et injecte dynamiquement le hash salé si fourni."""
    data = json.loads(Path(client_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "clientID" not in data:
        raise ValueError(f"Définition de client OpenHIM invalide : {client_path}")
    if client_password:
        salt = secrets.token_hex(16)
        data["passwordSalt"] = salt
        data["passwordHash"] = compute_openhim_sha512_hash(client_password, salt)
    return data


class OpenHIMProvisioner:
    """Client d'administration idempotent pour provisionner OpenHIM Core via HTTP."""

    def __init__(
        self,
        core_api_url: str = "https://localhost:5001",
        root_user: str | None = None,
        root_password: str | None = None,
        verify_tls: bool = False,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.core_api_url = core_api_url.rstrip("/")
        self.root_user = root_user
        self.root_password = root_password
        self.verify_tls = verify_tls
        self.timeout = timeout
        self._external_client = client

    def _get_client(self) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        return httpx.Client(verify=self.verify_tls, timeout=self.timeout)

    def check_heartbeat(self) -> bool:
        """Interroge `GET /heartbeat` sur OpenHIM Core."""
        client = self._get_client()
        should_close = self._external_client is None
        try:
            resp = client.get(f"{self.core_api_url}/heartbeat")
            return resp.status_code == 200
        except httpx.HTTPError:
            return False
        finally:
            if should_close:
                client.close()

    def _get_admin_headers(self, client: httpx.Client) -> dict[str, str]:
        if not self.root_user or not self.root_password:
            return {}
        resp = client.get(f"{self.core_api_url}/authenticate/{self.root_user}")
        resp.raise_for_status()
        payload = resp.json()
        return build_openhim_auth_headers(
            username=self.root_user,
            password=self.root_password,
            salt=str(payload["salt"]),
            ts_iso=str(payload["ts"]),
        )

    def provision_channel_and_client(
        self,
        channel_path: Path = DEFAULT_OPENHIM_CHANNEL_PATH,
        client_path: Path = DEFAULT_OPENHIM_CLIENT_PATH,
        client_password: str | None = None,
    ) -> dict[str, int]:
        """Provisionne le client pipeline et le canal FHIR sur OpenHIM Core."""
        channel_def = load_openhim_channel_definition(channel_path)
        client_def = load_openhim_client_definition(client_path, client_password=client_password)

        http_client = self._get_client()
        should_close = self._external_client is None
        try:
            headers = self._get_admin_headers(http_client)
            r_client = http_client.post(
                f"{self.core_api_url}/clients", json=client_def, headers=headers
            )
            r_channel = http_client.post(
                f"{self.core_api_url}/channels", json=channel_def, headers=headers
            )
            logger.info(
                "Provisionnement OpenHIM : client=%d, canal=%d",
                r_client.status_code,
                r_channel.status_code,
            )
            return {
                "client_status": r_client.status_code,
                "channel_status": r_channel.status_code,
            }
        finally:
            if should_close:
                http_client.close()
