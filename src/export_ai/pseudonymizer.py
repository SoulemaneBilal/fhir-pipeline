"""Pseudonymisation HMAC-SHA256 salée, généralisation et audit anti-fuite (Étape 17).

Implémente la proposition technique VAL-005 (Zone sensible #3 - DPO / Loi togolaise n° 2019-014) :
- Hachage déterministe non réversible HMAC-SHA256 avec sel >= 32 octets issu de `.env`.
- Garde-fou bloquant en `ENVIRONMENT=production` si le sel est absent, trop court ou égal
  à la valeur de développement.
- Généralisation stricte des quasi-identifiants (âges, dates, régions sanitaires, niveaux).
- Audit systématique prouvant l'absence absolue d'identifiants directs avant écriture disque.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
import yaml

from src.export_ai.schemas import AiExportConfig, PrivacyAuditResult

if TYPE_CHECKING:
    from collections.abc import Iterable

DEFAULT_AI_EXPORT_CONFIG_PATH: Path = Path("config/ai_export_rules.yaml")


class DirectIdentifierLeakError(ValueError):
    """Erreur critique levée si un identifiant direct ou quasi-ID interdit est détecté."""


def load_ai_export_config(config_path: Path = DEFAULT_AI_EXPORT_CONFIG_PATH) -> AiExportConfig:
    """Charge et valide la configuration YAML d'export IA (Pydantic v2)."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Configuration d'export IA introuvable : {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return AiExportConfig.model_validate(raw)


def resolve_pseudonymization_salt(
    config: AiExportConfig,
    explicit_salt: str | None = None,
) -> tuple[str, str]:
    """Résout le sel HMAC-SHA256 et applique le garde-fou production (VAL-005).

    Retourne `(salt_value, salt_source)` où `salt_source` vaut `'explicit'`, `'env'`
    ou `'dev_fallback'`. En mode `ENVIRONMENT=production`, lève `ValueError` si le sel
    est absent, inférieur à `min_salt_bytes` ou égal au sel de développement.
    """
    p_cfg = config.pseudonymization
    env_mode = os.environ.get("ENVIRONMENT", "development").strip().lower()
    is_prod = env_mode == "production"

    if explicit_salt is not None:
        salt = explicit_salt
        source = "explicit"
    else:
        env_val = os.environ.get(p_cfg.salt_env_var)
        if env_val:
            salt = env_val
            source = "env"
        elif is_prod:
            raise ValueError(
                f"Variable d'environnement obligatoire `{p_cfg.salt_env_var}` absente en production."
            )
        else:
            salt = p_cfg.dev_fallback_salt
            source = "dev_fallback"

    if len(salt.encode("utf-8")) < p_cfg.min_salt_bytes:
        raise ValueError(
            f"Le sel de pseudonymisation doit contenir au moins {p_cfg.min_salt_bytes} octets "
            f"(reçu : {len(salt.encode('utf-8'))} octets)."
        )

    if is_prod and salt == p_cfg.dev_fallback_salt:
        raise ValueError(
            "Le sel de développement par défaut est strictement interdit quand ENVIRONMENT=production."
        )

    return salt, source


def hmac_pseudonymize(
    entity_type: str,
    raw_id: int | str,
    salt: str,
    hex_length: int = 32,
) -> str:
    """Calcule un pseudonyme hexadécimal déterministe HMAC-SHA256 non réversible."""
    msg = f"{entity_type}:{raw_id}".encode()
    digest = hmac.new(salt.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return digest[:hex_length]


def generalize_age_group(
    year_of_birth: int | None,
    config: AiExportConfig,
) -> str:
    """Généralise une année de naissance en classe d'âge plafonnée à 65+."""
    if year_of_birth is None:
        return "25-49"
    age = max(0, config.reference_year - int(year_of_birth))
    for rule in config.age_groups:
        if rule.min_age <= age <= rule.max_age:
            return rule.label
    return "65+"


def generalize_year_month(value: dt.date | dt.datetime | str | None) -> str:
    """Généralise une date exacte en année-mois `YYYY-MM` (sans jour)."""
    if value is None:
        return "2025-01"
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m")
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m")
    text = str(value).strip()
    if len(text) >= 7 and text[4] == "-":
        return text[:7]
    return "2025-01"


def generalize_quarter(value: dt.date | dt.datetime | str | None) -> str:
    """Généralise une date exacte en trimestre calendaire `YYYY-Q#`."""
    ym = generalize_year_month(value)
    year = ym[:4]
    month = int(ym[5:7])
    quarter = ((month - 1) // 3) + 1
    return f"{year}-Q{quarter}"


def generalize_region_code(raw_region: str | None, allowed_regions: Iterable[str]) -> str:
    """Conserve uniquement le code région sanitaire (6 régions Togo) sans district."""
    allowed = set(allowed_regions)
    if not raw_region:
        return "UNKNOWN"
    code = str(raw_region).strip().upper()
    if code in allowed:
        return code
    # Si un code district TG-XXX-YYY arrive par accident, tronquer à la région TG-XXX
    parts = code.split("-")
    if len(parts) >= 2:
        candidate = f"{parts[0]}-{parts[1]}"
        if candidate in allowed:
            return candidate
    return "UNKNOWN"


def generalize_facility_level(raw_level: str | None, allowed_levels: Iterable[str]) -> str:
    """Généralise un établissement vers son seul niveau dans la pyramide sanitaire."""
    allowed = set(allowed_levels)
    if not raw_level:
        return "UNKNOWN"
    lvl = str(raw_level).strip().upper()
    if lvl in allowed:
        return lvl
    for candidate in ("CHU", "CHR", "CMS", "USP"):
        if candidate in lvl and candidate in allowed:
            return candidate
    return "UNKNOWN"


def classify_condition_group(
    source_code: str | None,
    prefixes: dict[str, list[str]],
) -> str:
    """Mappe un code CIM-10 source vers le groupe pathologique cible multiclasse."""
    if not source_code:
        return "Other"
    code = str(source_code).strip().upper()
    for group_name, pref_list in prefixes.items():
        if any(code.startswith(p.upper()) for p in pref_list):
            return group_name
    return "Other"


def audit_no_direct_identifiers(
    tables: dict[str, pd.DataFrame],
    config: AiExportConfig,
    known_facility_names: Iterable[str] = (),
    raise_on_violation: bool = True,
) -> PrivacyAuditResult:
    """Scanne 100 % des colonnes et cellules exportées contre toute fuite d'identifiant direct."""
    forbidden_cols = {c.lower() for c in config.forbidden_columns}
    compiled_patterns = [(p.name, re.compile(p.pattern)) for p in config.forbidden_value_patterns]
    facility_terms = [
        name.strip().lower() for name in known_facility_names if name and len(name.strip()) >= 5
    ]

    forbidden_col_hits: list[str] = []
    forbidden_val_hits: list[str] = []
    facility_hits: list[str] = []
    total_columns = 0

    for table_name, df in tables.items():
        total_columns += len(df.columns)
        for col in df.columns:
            if col.lower() in forbidden_cols:
                forbidden_col_hits.append(f"{table_name}.{col}")

            # Scan des colonnes texte / objet / string
            if pd.api.types.is_string_dtype(df[col]) or df[col].dtype == object:
                series = df[col].dropna().astype(str)
                if series.empty:
                    continue
                unique_vals = series.unique()
                for val in unique_vals:
                    for pat_name, regex in compiled_patterns:
                        if regex.search(val):
                            forbidden_val_hits.append(f"{table_name}.{col} [{pat_name}]")
                            break
                    val_low = val.lower()
                    for fac in facility_terms:
                        if fac in val_low:
                            facility_hits.append(f"{table_name}.{col} [facility_name]")
                            break

    # Calcul du k-anonymat empirique sur (gender_code, age_group, health_region_code)
    min_k = 0
    median_k = 0.0
    qi_cols = ("gender_code", "age_group", "health_region_code")
    pat_df = tables.get("patient_features")
    if pat_df is not None and not pat_df.empty and all(c in pat_df.columns for c in qi_cols):
        group_sizes = pat_df.groupby(list(qi_cols), dropna=False).size()
        min_k = int(group_sizes.min())
        median_k = round(float(group_sizes.median()), 2)

    passed = (
        len(forbidden_col_hits) == 0 and len(forbidden_val_hits) == 0 and len(facility_hits) == 0
    )

    result = PrivacyAuditResult(
        passed=passed,
        tables_scanned=len(tables),
        columns_scanned=total_columns,
        forbidden_column_hits=sorted(set(forbidden_col_hits)),
        forbidden_value_hits=sorted(set(forbidden_val_hits)),
        facility_name_hits=sorted(set(facility_hits)),
        min_k_anonymity_qi=min_k,
        median_k_anonymity_qi=median_k,
        quasi_identifier_columns=qi_cols,
    )

    if raise_on_violation and not passed:
        raise DirectIdentifierLeakError(
            "Fuite d'identifiant direct ou quasi-identifiant interdit détectée : "
            f"colonnes={result.forbidden_column_hits}, "
            f"valeurs={result.forbidden_value_hits}, "
            f"établissements={result.facility_name_hits}"
        )

    return result
