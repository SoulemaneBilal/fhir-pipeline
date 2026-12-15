"""Assemblage de Bundles FHIR R4 de type `transaction` triés topologiquement."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fhir.resources.R4B.bundle import Bundle

from src.fhir_transform.ids import (
    TOGO_FHIR_NAMESPACE,
    deterministic_fhir_id,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from src.fhir_transform.schemas import MappedResourceRecord


def sort_resources_topologically(
    records: Sequence[MappedResourceRecord],
    dependency_order: Sequence[str],
) -> list[MappedResourceRecord]:
    """Trie les ressources de manière déterministe selon l'ordre topologique des dépendances.

    Ordre :
    1. Rang du `resource_type` dans `dependency_order` (les types inconnus en dernier).
    2. `hierarchy_depth` croissant (pour garantir MSHP -> DRS -> DPS -> FOSA sur `Organization`).
    3. `fhir_id` lexicographique (déterminisme absolu indépendant de l'ordre d'entrée).
    """
    rank_map = {res_type: idx for idx, res_type in enumerate(dependency_order)}
    default_rank = len(rank_map)
    return sorted(
        records,
        key=lambda rec: (
            rank_map.get(rec.resource_type, default_rank),
            rec.hierarchy_depth,
            rec.fhir_id,
        ),
    )


def assemble_transaction_bundles(
    records: Sequence[MappedResourceRecord],
    bundle_size: int = 50,
    request_method: str = "PUT",
    namespace: uuid.UUID = TOGO_FHIR_NAMESPACE,
    prefix: str = "clinical",
) -> list[dict[str, Any]]:
    """Découpe une liste déjà triée de ressources en Bundles transactionnels FHIR R4 validés.

    Chaque Bundle reçoit un `id` UUID v5 déterministe dérivé de son préfixe et de la liste
    des `(resource_type, fhir_id)` contenus, garantissant une idempotence bit-à-bit.

    Args:
        records: Liste ordonnée de `MappedResourceRecord`.
        bundle_size: Nombre maximal d'entrées par Transaction Bundle (strictement >= 1).
        request_method: Méthode HTTP transactionnelle (`"PUT"` recommandé pour upsert idempotent).
        namespace: Espace de noms UUID v5.
        prefix: Préfixe logique du lot (`"clinical"` ou `"measure_report"`).

    Returns:
        Liste de dictionnaires JSON de Bundles `type="transaction"` validés via `fhir.resources.R4B`.

    Raises:
        ValueError: Si `bundle_size < 1`.
    """
    if bundle_size < 1:
        raise ValueError(f"bundle_size doit être >= 1, reçu : {bundle_size}")
    if not records:
        return []

    bundles: list[dict[str, Any]] = []
    for batch_idx in range(0, len(records), bundle_size):
        chunk = records[batch_idx : batch_idx + bundle_size]
        chunk_sig = "|".join(f"{r.resource_type}/{r.fhir_id}" for r in chunk)
        bundle_id = deterministic_fhir_id(
            "Bundle",
            f"{prefix}:{batch_idx // bundle_size + 1:04d}:{chunk_sig}",
            namespace=namespace,
        )

        entries: list[dict[str, Any]] = []
        for rec in chunk:
            req_url = (
                f"{rec.resource_type}/{rec.fhir_id}"
                if request_method == "PUT"
                else rec.resource_type
            )
            entries.append(
                {
                    "fullUrl": f"urn:uuid:{rec.fhir_id}",
                    "resource": rec.resource,
                    "request": {
                        "method": request_method,
                        "url": req_url,
                    },
                }
            )

        bundle_dict: dict[str, Any] = {
            "resourceType": "Bundle",
            "id": bundle_id,
            "type": "transaction",
            "entry": entries,
        }
        # Validation structurelle stricte via fhir.resources.R4B
        Bundle.parse_obj(bundle_dict)
        bundles.append(bundle_dict)

    return bundles
