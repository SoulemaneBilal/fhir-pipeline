"""Validation de sécurité des variables d'environnement (Étape 19).

Vérifie que les mots de passe, jetons d'accès HAPI/OpenHIM et le sel de
pseudonymisation ne reposent pas sur des gabarits de développement lorsque
`ENVIRONMENT=production`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from src.security.schemas import EnvSecurityCheckResult

if TYPE_CHECKING:
    from collections.abc import Mapping

_REQUIRED_SECURITY_VARS: tuple[tuple[str, int], ...] = (
    ("POSTGRES_PASSWORD", 16),
    ("OPENHIM_ROOT_PASSWORD", 16),
    ("OPENHIM_CLIENT_PASSWORD", 16),
    ("HAPI_FHIR_AUTH_TOKEN", 16),
    ("PSEUDONYMIZATION_SALT", 32),
)

_WEAK_MARKERS: tuple[str, ...] = (
    "change_me",
    "dev_only",
    "dev_insecure",
    "password_dev",
    "replace_in_production",
    "example",
)


def _parse_dotenv_file(env_file: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_file.exists():
        return values
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_val = val.strip().strip('"').strip("'")
        values[key.strip()] = clean_val
    return values


def validate_security_environment(
    env: Mapping[str, str] | None = None,
    *,
    env_file: Path | None = None,
    mode_override: str | None = None,
) -> EnvSecurityCheckResult:
    """Audite la présence et la robustesse des variables d'environnement sensibles."""
    merged: dict[str, str] = {}
    if env_file is not None:
        merged.update(_parse_dotenv_file(Path(env_file)))
    merged.update(dict(os.environ) if env is None else dict(env))

    mode = (mode_override or merged.get("ENVIRONMENT") or "development").strip().lower()
    is_prod = mode == "production"

    issues: list[str] = []
    warnings: list[str] = []
    checked = [name for name, _ in _REQUIRED_SECURITY_VARS]

    for var_name, min_len in _REQUIRED_SECURITY_VARS:
        raw_val = merged.get(var_name, "")
        if not raw_val:
            msg = f"Variable sensible `{var_name}` non définie dans l'environnement."
            if is_prod:
                issues.append(msg)
            else:
                warnings.append(msg + " (toléré hors production)")
            continue

        val_low = raw_val.lower()
        if any(marker in val_low for marker in _WEAK_MARKERS):
            msg = (
                f"Variable `{var_name}` utilise une valeur gabarit de développement non sécurisée."
            )
            if is_prod:
                issues.append(msg)
            else:
                warnings.append(msg)

        if len(raw_val.encode("utf-8")) < min_len:
            msg = f"Variable `{var_name}` trop courte (< {min_len} octets requis en production)."
            if is_prod:
                issues.append(msg)
            else:
                warnings.append(msg)

    return EnvSecurityCheckResult(
        environment=mode,
        passed=len(issues) == 0,
        checked_variables=checked,
        issues=issues,
        warnings=warnings,
    )
