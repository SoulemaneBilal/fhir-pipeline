"""Identifiants déterministes UUID v5, métadonnées de traçabilité et index de références FHIR.

Garantit :
- l'idempotence absolue par identifiants UUID v5 (AGENT.md §2 Principe #3) ;
- la traçabilité complète jusqu'à la ligne source dans `meta.source` et `meta.tag` (Principe #2) ;
- la résolution centralisée et la certification « zéro référence brisée » via `ReferenceIndex`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from typing import TYPE_CHECKING, Any

from src.fhir_transform.schemas import (
    BrokenReference,
    ReferenceAuditResult,
    TraceabilityMeta,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

TOGO_FHIR_NAMESPACE: uuid.UUID = uuid.uuid5(
    uuid.NAMESPACE_URL,
    "http://interop-sante.gouv.tg/fhir",
)


def namespace_from_url(namespace_url: str) -> uuid.UUID:
    """Dérive de façon déterministe un UUID d'espace de noms depuis une URL canonique."""
    return uuid.uuid5(uuid.NAMESPACE_URL, namespace_url.strip())


def deterministic_fhir_id(
    resource_type: str,
    business_key: str,
    namespace: uuid.UUID = TOGO_FHIR_NAMESPACE,
) -> str:
    """Génère un identifiant FHIR R4 déterministe RFC 4122 UUID v5.

    Args:
        resource_type: Type de ressource FHIR (ex. `'Patient'`, `'Encounter'`).
        business_key: Clé métier stable (ex. `mpi_id`, `encounter_id`, `facility_code`).
        namespace: Espace de noms UUID fixe du projet.

    Returns:
        Chaîne UUID v5 (36 caractères, conforme aux contraintes d'ID FHIR `[A-Za-z0-9\\-\\.]{1,64}`).

    Raises:
        ValueError: Si `resource_type` ou `business_key` est vide.
    """
    rt = resource_type.strip()
    key = business_key.strip()
    if not rt or not key:
        raise ValueError("resource_type et business_key doivent être non vides pour UUID v5.")
    return str(uuid.uuid5(namespace, f"{rt}:{key}"))


def format_iso_date(value: Any) -> str | None:
    """Normalise une date/datetime ou chaîne en date ISO `YYYY-MM-DD`."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat"}:
        return None
    return text[:10] if len(text) >= 10 else text


def format_iso_datetime(value: Any) -> str | None:
    """Normalise un horodatage Python/Pandas ou chaîne en ISO 8601 UTC (`...Z`)."""
    if value is None:
        return None
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=dt.UTC).isoformat().replace("+00:00", "Z")
        return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, dt.date):
        return f"{value.isoformat()}T00:00:00Z"
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat"}:
        return None
    if "T" not in text and len(text) == 10:
        return f"{text}T00:00:00Z"
    return text


def extract_traceability(row: dict[str, Any], fallback_id: str) -> TraceabilityMeta:
    """Extrait les 5 champs de traçabilité d'une ligne canonique Parquet."""
    source_file = str(row.get("source_file") or "unknown")
    raw_row = row.get("source_row")
    source_row = int(raw_row) if raw_row is not None and str(raw_row).isdigit() else 0
    source_id = str(row.get("source_id") or fallback_id)
    ingested_at = format_iso_datetime(row.get("ingested_at")) or "1970-01-01T00:00:00Z"
    content_hash = str(row.get("content_hash") or "")
    if not content_hash:
        canonical_payload = json.dumps(
            {k: str(v) for k, v in sorted(row.items())},
            sort_keys=True,
            ensure_ascii=False,
        )
        content_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
    return TraceabilityMeta(
        source_file=source_file,
        source_row=source_row,
        source_id=source_id,
        ingested_at=ingested_at,
        content_hash=content_hash,
    )


def build_traceability_meta(
    profile_url: str | None,
    trace: TraceabilityMeta,
    traceability_system: str,
) -> dict[str, Any]:
    """Construit l'objet FHIR `meta` embarquant le profil Togo et la traçabilité source.

    Utilise exclusivement des champs standards FHIR R4 (`meta.profile`, `meta.source`,
    `meta.tag`) sans jamais injecter d'horodatage volatile.
    """
    meta: dict[str, Any] = {
        "source": f"urn:togo-fhir-pipeline:{trace.source_file}#{trace.source_row}",
        "tag": [
            {"system": traceability_system, "code": "source-file", "display": trace.source_file},
            {
                "system": traceability_system,
                "code": "source-row",
                "display": str(trace.source_row),
            },
            {
                "system": traceability_system,
                "code": "ingested-at",
                "display": trace.ingested_at,
            },
            {
                "system": traceability_system,
                "code": "content-hash",
                "display": trace.content_hash,
            },
        ],
    }
    if profile_url:
        meta["profile"] = [profile_url]
    return meta


def _collect_references(obj: Any, current_path: str, acc: list[tuple[str, str]]) -> None:
    """Parcourt récursivement une ressource FHIR pour extraire toutes les références internes."""
    if isinstance(obj, dict):
        ref = obj.get("reference")
        if isinstance(ref, str) and ref and not ref.startswith("#"):
            acc.append((f"{current_path}.reference" if current_path else "reference", ref))
        for key, value in obj.items():
            if key == "reference":
                continue
            next_path = f"{current_path}.{key}" if current_path else key
            _collect_references(value, next_path, acc)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _collect_references(item, f"{current_path}[{idx}]", acc)


class ReferenceIndex:
    """Index centralisé des identifiants FHIR permettant de résoudre et auditer les références."""

    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], str] = {}
        self._registered_refs: set[str] = set()

    def register(
        self,
        resource_type: str,
        primary_key: str,
        fhir_id: str,
        aliases: Sequence[str] = (),
    ) -> str:
        """Enregistre une ressource dans l'index sous sa clé principale et ses alias éventuels.

        Returns:
            La référence relative FHIR `"{resource_type}/{fhir_id}"`.
        """
        ref = f"{resource_type}/{fhir_id}"
        self._registered_refs.add(ref)
        self._by_key[(resource_type, str(primary_key))] = ref
        self._by_key[(resource_type, fhir_id)] = ref
        for alias in aliases:
            if alias is not None and str(alias).strip():
                self._by_key[(resource_type, str(alias))] = ref
        return ref

    def resolve(self, resource_type: str, key: str | None) -> str | None:
        """Résout une clé métier ou alias vers sa référence FHIR `"{resource_type}/{fhir_id}"`."""
        if key is None:
            return None
        key_str = str(key).strip()
        if not key_str:
            return None
        direct = self._by_key.get((resource_type, key_str))
        if direct is not None:
            return direct
        candidate_ref = f"{resource_type}/{key_str}"
        if candidate_ref in self._registered_refs:
            return candidate_ref
        return None

    def contains_reference(self, reference: str) -> bool:
        """Indique si une référence FHIR relative est présente dans l'index."""
        return reference in self._registered_refs

    @property
    def registered_count(self) -> int:
        """Nombre total de ressources distinctes enregistrées."""
        return len(self._registered_refs)

    def audit_resources(self, resources: Sequence[dict[str, Any]]) -> ReferenceAuditResult:
        """Audite 100 % des références internes d'un ensemble de ressources FHIR."""
        total = 0
        resolved = 0
        broken: list[BrokenReference] = []

        for res in resources:
            res_type = str(res.get("resourceType") or "Unknown")
            res_id = str(res.get("id") or "")
            refs: list[tuple[str, str]] = []
            _collect_references(res, res_type, refs)
            for path, target_ref in refs:
                total += 1
                if self.contains_reference(target_ref):
                    resolved += 1
                else:
                    broken.append(
                        BrokenReference(
                            source_resource_type=res_type,
                            source_fhir_id=res_id,
                            path=path,
                            target_reference=target_ref,
                        )
                    )

        return ReferenceAuditResult(
            total_references=total,
            resolved_references=resolved,
            broken_references=broken,
        )
