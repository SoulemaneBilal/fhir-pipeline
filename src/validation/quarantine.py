"""Filtrage des Bundles validés (couche finale 0 erreur) et registre des rejets (Étape 13).

Sépare les entrées valides (0 erreur) des entrées en erreur à envoyer en quarantaine.
Garantit qu'aucune ressource présentant une `IssueSeverity.ERROR` ne passe dans le Bundle
de la couche finale validée.

S'appuie sur le socle partagé :mod:`src.common.quarantine` pour la persistance
Parquet/JSONL des rejets.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from src.common.quarantine import QuarantineManager as _CommonQuarantineManager
from src.fhir_transform.ids import TOGO_FHIR_NAMESPACE, deterministic_fhir_id
from src.validation.schemas import (
    BundleValidationResult,
    IssueSeverity,
    RejectionRecord,
    ValidationIssue,
)

REJECTION_PARQUET_FILENAME: str = "fhir_validation_rejections.parquet"
REJECTION_JSONL_FILENAME: str = "fhir_validation_rejections.jsonl"


def _extract_trace_from_resource(resource: dict[str, Any]) -> tuple[str, int, str]:
    """Extrait `(source_file, source_row, content_hash)` depuis `resource.meta.tag`."""
    source_file = "unknown"
    source_row = 0
    content_hash = ""

    meta = resource.get("meta")
    if isinstance(meta, dict):
        tags = meta.get("tag")
        if isinstance(tags, list):
            for tag in tags:
                if not isinstance(tag, dict):
                    continue
                code = str(tag.get("code") or "")
                display = str(tag.get("display") or "")
                if code == "source-file":
                    source_file = display or source_file
                elif code == "source-row" and display.isdigit():
                    source_row = int(display)
                elif code == "content-hash":
                    content_hash = display
    return source_file, source_row, content_hash


def _extract_profile_from_resource(resource: dict[str, Any]) -> str:
    """Retourne la première URI de profil déclarée dans `meta.profile` si présente."""
    meta = resource.get("meta")
    if isinstance(meta, dict):
        profiles = meta.get("profile")
        if isinstance(profiles, list) and profiles:
            return str(profiles[0])
    return ""


def filter_bundle_and_collect_rejections(
    bundle_data: dict[str, Any],
    bundle_file: str,
    validation_result: BundleValidationResult,
) -> tuple[dict[str, Any] | None, list[RejectionRecord]]:
    """Sépare les entrées valides (0 erreur) des entrées en erreur à envoyer en quarantaine.

    Garantit qu'aucune ressource présentant une `IssueSeverity.ERROR` ne passe dans le Bundle
    de la couche finale validée. Les messages `WARNING` et `INFORMATION` ne bloquent pas
    l'entrée mais restent consignés dans les rapports.

    Args:
        bundle_data: Dictionnaire JSON du Bundle source.
        bundle_file: Nom relatif du fichier Bundle (ex. `bundles/bundle_0001.json`).
        validation_result: Résultat classé issu de `hl7_java` ou `togo_ig_local`.

    Returns:
        Tuple `(bundle_valide_ou_None, liste_des_rejets)`.
    """
    entries = bundle_data.get("entry")
    if not isinstance(entries, list):
        return None, [
            RejectionRecord(
                bundle_file=bundle_file,
                entry_index=-1,
                resource_type="Bundle",
                resource_id=str(bundle_data.get("id") or ""),
                profile_url="",
                severity=IssueSeverity.ERROR.value,
                issue_code="bundle-invalid-structure",
                fhir_path="Bundle.entry",
                message="Bundle sans liste d'entrées exploitable.",
                source_file=bundle_file,
                source_row=0,
                content_hash="",
                raw_resource_json=json.dumps(bundle_data, sort_keys=True, ensure_ascii=False),
            )
        ]

    errors_by_entry: dict[int, list[ValidationIssue]] = defaultdict(list)
    bundle_level_errors: list[ValidationIssue] = []
    for issue in validation_result.issues:
        if issue.severity != IssueSeverity.ERROR:
            continue
        if issue.entry_index is not None and 0 <= issue.entry_index < len(entries):
            errors_by_entry[issue.entry_index].append(issue)
        else:
            bundle_level_errors.append(issue)

    # Si une erreur bloquante affecte le Bundle entier sans entry_index ciblé, rejeter tout le lot
    if bundle_level_errors and not errors_by_entry:
        rejections: list[RejectionRecord] = []
        primary_err = bundle_level_errors[0]
        for idx, entry in enumerate(entries):
            res = entry.get("resource") if isinstance(entry, dict) else {}
            res_dict = res if isinstance(res, dict) else {}
            s_file, s_row, c_hash = _extract_trace_from_resource(res_dict)
            rejections.append(
                RejectionRecord(
                    bundle_file=bundle_file,
                    entry_index=idx,
                    resource_type=str(res_dict.get("resourceType") or "Unknown"),
                    resource_id=str(res_dict.get("id") or ""),
                    profile_url=_extract_profile_from_resource(res_dict),
                    severity=IssueSeverity.ERROR.value,
                    issue_code=primary_err.code,
                    fhir_path=primary_err.path,
                    message=primary_err.message,
                    source_file=s_file,
                    source_row=s_row,
                    content_hash=c_hash,
                    raw_resource_json=json.dumps(res_dict, sort_keys=True, ensure_ascii=False),
                )
            )
        return None, rejections

    valid_entries: list[dict[str, Any]] = []
    rejections = []

    for idx, entry in enumerate(entries):
        entry_errors = errors_by_entry.get(idx)
        if not entry_errors:
            valid_entries.append(entry)
            continue

        res = entry.get("resource") if isinstance(entry, dict) else {}
        res_dict = res if isinstance(res, dict) else {}
        s_file, s_row, c_hash = _extract_trace_from_resource(res_dict)
        res_type = str(res_dict.get("resourceType") or "Unknown")
        res_id = str(res_dict.get("id") or "")
        prof_url = _extract_profile_from_resource(res_dict)
        raw_json = json.dumps(res_dict, sort_keys=True, ensure_ascii=False)

        for err in entry_errors:
            rejections.append(
                RejectionRecord(
                    bundle_file=bundle_file,
                    entry_index=idx,
                    resource_type=res_type,
                    resource_id=res_id,
                    profile_url=prof_url,
                    severity=err.severity.value,
                    issue_code=err.code,
                    fhir_path=err.path,
                    message=err.message,
                    source_file=s_file,
                    source_row=s_row,
                    content_hash=c_hash,
                    raw_resource_json=raw_json,
                )
            )

    if not valid_entries:
        return None, rejections

    if not rejections:
        return bundle_data, []

    # Ré-identifie déterministement un Bundle filtré (UUID v5, idempotence bit-à-bit)
    sig = "|".join(
        f"{e['resource'].get('resourceType')}/{e['resource'].get('id')}"
        for e in valid_entries
        if isinstance(e, dict) and isinstance(e.get("resource"), dict)
    )
    filtered_bundle = dict(bundle_data)
    filtered_bundle["id"] = deterministic_fhir_id(
        "Bundle",
        f"validated:{bundle_file}:{sig}",
        namespace=TOGO_FHIR_NAMESPACE,
    )
    filtered_bundle["entry"] = valid_entries
    return filtered_bundle, rejections


def write_rejection_registry(
    rejections: list[RejectionRecord],
    quarantine_dir: Path,
) -> tuple[Path, Path]:
    """Persiste le registre déterministe des rejets en Parquet (SNAPPY) et NDJSON (`.jsonl`).

    Délègue également l'enregistrement au socle partagé
    :class:`src.common.quarantine.QuarantineManager` pour un miroir commun.
    """
    q_dir = Path(quarantine_dir)
    q_dir.mkdir(parents=True, exist_ok=True)

    sorted_rejs = sorted(
        rejections,
        key=lambda r: (r.bundle_file, r.entry_index, r.resource_type, r.resource_id, r.fhir_path),
    )

    rows = [
        {
            "bundle_file": r.bundle_file,
            "entry_index": r.entry_index,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "profile_url": r.profile_url,
            "severity": r.severity,
            "issue_code": r.issue_code,
            "fhir_path": r.fhir_path,
            "message": r.message,
            "source_file": r.source_file,
            "source_row": r.source_row,
            "content_hash": r.content_hash,
            "raw_resource_json": r.raw_resource_json,
        }
        for r in sorted_rejs
    ]

    schema = pa.schema(
        [
            ("bundle_file", pa.string()),
            ("entry_index", pa.int64()),
            ("resource_type", pa.string()),
            ("resource_id", pa.string()),
            ("profile_url", pa.string()),
            ("severity", pa.string()),
            ("issue_code", pa.string()),
            ("fhir_path", pa.string()),
            ("message", pa.string()),
            ("source_file", pa.string()),
            ("source_row", pa.int64()),
            ("content_hash", pa.string()),
            ("raw_resource_json", pa.string()),
        ]
    )
    parquet_path = q_dir / REJECTION_PARQUET_FILENAME
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), parquet_path, compression="snappy")

    jsonl_path = q_dir / REJECTION_JSONL_FILENAME
    jsonl_content = "".join(
        json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n" for row in rows
    )
    jsonl_path.write_text(jsonl_content, encoding="utf-8")

    # Enregistrement également dans le socle commun (socle partagé)
    try:
        common_mgr = _CommonQuarantineManager(
            default_path=q_dir / "fhir_validation_rejections.parquet"
        )
        for r in sorted_rejs:
            common_mgr.record(
                source_file=r.bundle_file,
                entity_type=r.resource_type,
                reason_code=r.issue_code,
                error_message=r.message,
                source_row=r.entry_index,
                raw_data={
                    "resource_id": r.resource_id,
                    "profile_url": r.profile_url,
                    "fhir_path": r.fhir_path,
                    "severity": r.severity,
                    "content_hash": r.content_hash,
                    "raw_resource_json": r.raw_resource_json,
                },
            )
        common_mgr.save(path=q_dir / "fhir_validation_rejections_common.parquet")
    except Exception:
        # Le socle commun ne doit jamais bloquer la validation FHIR
        pass

    return parquet_path, jsonl_path
