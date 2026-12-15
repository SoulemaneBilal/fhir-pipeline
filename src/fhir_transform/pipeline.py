"""Orchestrateur principal de transformation du modèle canonique vers HL7 FHIR R4 (Étape 12).

Lit les tables Parquet de `data/canonical/`, applique les 10 mappers déclaratifs dans l'ordre
topologique, valide 100 % des ressources via `fhir.resources.R4B` (et optionnellement contre les
9 profils IG Togo), audite l'intégrité référentielle (0 référence brisée), isole tout rejet en
quarantaine sans bloquer le lot, et persiste les Transaction Bundles de façon idempotente.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from fhir.resources.R4B import construct_fhir_element
from pydantic import ValidationError as PydanticV2ValidationError
from pydantic.v1.error_wrappers import ValidationError as PydanticV1ValidationError

from src.fhir_transform.bundler import (
    assemble_transaction_bundles,
    sort_resources_topologically,
)
from src.fhir_transform.config import (
    DEFAULT_FHIR_MAPPING_CONFIG_PATH,
    load_fhir_mapping_config,
)
from src.fhir_transform.ids import ReferenceIndex, namespace_from_url
from src.fhir_transform.mappers import (
    map_conditions,
    map_encounters,
    map_immunizations,
    map_locations,
    map_measure_reports,
    map_medications,
    map_observations,
    map_organizations,
    map_patients,
    map_procedures,
)
from src.fhir_transform.schemas import (
    FhirGenerationSummary,
    FhirMappingConfig,
    FhirQuarantineRecord,
    MappedResourceRecord,
)
from src.ig.validator import ResourceValidator

logger = logging.getLogger(__name__)

FHIRValidationError = (PydanticV1ValidationError, PydanticV2ValidationError)

DEFAULT_CANONICAL_DIR: Path = Path("data/canonical")
DEFAULT_OUTPUT_DIR: Path = Path("data/gold/fhir")
DEFAULT_QUARANTINE_DIR: Path = Path("data/quarantine")


def _read_parquet_rows(path: Path) -> list[dict[str, Any]]:
    """Lit une table Parquet en liste de dictionnaires Python si le fichier existe."""
    if not path.exists():
        logger.warning("Table canonique absente (ignorée) : %s", path)
        return []
    return pq.read_table(path).to_pylist()


def _load_unapproved_terms(canonical_dir: Path) -> set[str]:
    """Charge les termes terminologiques au statut != 'validé' depuis terminology_mappings.parquet."""
    path = canonical_dir / "terminology_mappings.parquet"
    if not path.exists():
        return set()
    rows = pq.read_table(path).to_pylist()
    pending: set[str] = set()
    for row in rows:
        if str(row.get("status") or "").strip().lower() != "validé":
            for col in ("source_term", "normalized_source_term"):
                val = row.get(col)
                if val and str(val).strip():
                    pending.add(str(val).strip().lower())
    return pending


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Sérialise un objet JSON de manière strictement déterministe (UTF-8, clés triées)."""
    return (json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def _write_quarantine_parquet(
    records: list[FhirQuarantineRecord],
    quarantine_path: Path,
) -> None:
    """Persiste le registre Parquet de quarantaine FHIR R4 de manière déterministe."""
    quarantine_path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("entity_type", pa.string()),
            ("source_id", pa.string()),
            ("source_file", pa.string()),
            ("source_row", pa.int64()),
            ("content_hash", pa.string()),
            ("error_code", pa.string()),
            ("error_message", pa.string()),
            ("raw_payload_json", pa.string()),
        ]
    )
    sorted_records = sorted(
        records,
        key=lambda r: (r.entity_type, r.source_file, r.source_row, r.source_id, r.error_code),
    )
    table = pa.Table.from_pylist(
        [
            {
                "entity_type": r.entity_type,
                "source_id": r.source_id,
                "source_file": r.source_file,
                "source_row": r.source_row,
                "content_hash": r.content_hash,
                "error_code": r.error_code,
                "error_message": r.error_message,
                "raw_payload_json": r.raw_payload_json,
            }
            for r in sorted_records
        ],
        schema=schema,
    )
    pq.write_table(table, quarantine_path, compression="snappy")


def _write_resource_index_parquet(
    rows: list[dict[str, Any]],
    index_path: Path,
) -> None:
    """Persiste l'index Parquet de traçabilité de toutes les ressources FHIR générées."""
    index_path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("resource_type", pa.string()),
            ("fhir_id", pa.string()),
            ("profile_url", pa.string()),
            ("source_entity", pa.string()),
            ("source_id", pa.string()),
            ("source_file", pa.string()),
            ("source_row", pa.int64()),
            ("ingested_at", pa.string()),
            ("content_hash", pa.string()),
            ("bundle_file", pa.string()),
        ]
    )
    sorted_rows = sorted(rows, key=lambda r: (r["bundle_file"], r["resource_type"], r["fhir_id"]))
    table = pa.Table.from_pylist(sorted_rows, schema=schema)
    pq.write_table(table, index_path, compression="snappy")


class FhirTransformPipeline:
    """Pipeline de transformation déclaratif, idempotent et traçable vers FHIR R4."""

    def __init__(
        self,
        config: FhirMappingConfig | None = None,
        config_path: Path = DEFAULT_FHIR_MAPPING_CONFIG_PATH,
        profiles_dir: Path = Path("ig/fsh-generated/resources"),
    ) -> None:
        self.config: FhirMappingConfig = (
            config if config is not None else load_fhir_mapping_config(config_path)
        )
        self.profiles_dir: Path = Path(profiles_dir)

    def _validate_records(
        self,
        records: list[MappedResourceRecord],
        validate_ig: bool,
        patient_context: dict[str, dict[str, Any]],
    ) -> tuple[list[MappedResourceRecord], list[FhirQuarantineRecord], int, int]:
        """Valide 100 % des ressources via fhir.resources.R4B et optionnellement ResourceValidator."""
        accepted: list[MappedResourceRecord] = []
        rejected: list[FhirQuarantineRecord] = []
        ig_validator = ResourceValidator(profiles_dir=self.profiles_dir) if validate_ig else None
        ig_valid_count = 0
        ig_invalid_count = 0

        for rec in records:
            # 1. Validation structurelle stricte fhir.resources.R4B
            try:
                construct_fhir_element(rec.resource_type, rec.resource)
            except (FHIRValidationError, KeyError, LookupError, TypeError, ValueError) as exc:
                rejected.append(
                    FhirQuarantineRecord(
                        entity_type=rec.resource_type,
                        source_id=rec.traceability.source_id,
                        source_file=rec.traceability.source_file,
                        source_row=rec.traceability.source_row,
                        content_hash=rec.traceability.content_hash,
                        error_code="FHIR_R4_STRUCT_INVALID",
                        error_message=str(exc),
                        raw_payload_json=json.dumps(rec.resource, ensure_ascii=False),
                    )
                )
                continue

            # 2. Validation contre les profils Togo (pour les 9 types profilés)
            if ig_validator is not None and rec.profile_url:
                report = ig_validator.validate_resource(
                    rec.resource,
                    profile_url=rec.profile_url,
                    context_patients=patient_context,
                )
                if not report.is_valid:
                    ig_invalid_count += 1
                    err_summary = "; ".join(
                        f"[{e.rule_id}] {e.path}: {e.message}" for e in report.errors
                    )
                    rejected.append(
                        FhirQuarantineRecord(
                            entity_type=rec.resource_type,
                            source_id=rec.traceability.source_id,
                            source_file=rec.traceability.source_file,
                            source_row=rec.traceability.source_row,
                            content_hash=rec.traceability.content_hash,
                            error_code="FHIR_IG_PROFILE_INVALID",
                            error_message=err_summary,
                            raw_payload_json=json.dumps(rec.resource, ensure_ascii=False),
                        )
                    )
                    continue
                ig_valid_count += 1

            accepted.append(rec)

        return accepted, rejected, ig_valid_count, ig_invalid_count

    def run(
        self,
        canonical_dir: Path = DEFAULT_CANONICAL_DIR,
        output_dir: Path = DEFAULT_OUTPUT_DIR,
        quarantine_dir: Path = DEFAULT_QUARANTINE_DIR,
        bundle_size: int | None = None,
        validate_ig: bool = True,
        dry_run: bool = False,
    ) -> FhirGenerationSummary:
        """Exécute la transformation complète du Lakehouse canonique vers `data/gold/fhir/`.

        Args:
            canonical_dir: Répertoire source contenant les tables Parquet canoniques.
            output_dir: Répertoire cible pour les Bundles JSON, l'index et le manifeste.
            quarantine_dir: Répertoire pour `fhir_transform_quarantine.parquet`.
            bundle_size: Taille des Transaction Bundles (défaut depuis YAML : 50).
            validate_ig: Si True, valide chaque ressource clinique contre les profils IG Togo.
            dry_run: Si True, exécute tout le mapping/validation sans rien écrire sur disque.

        Returns:
            Instance de `FhirGenerationSummary` avec métriques et empreinte SHA-256.

        Raises:
            FileNotFoundError: Si `canonical_dir` n'existe pas.
            ValueError: Si `bundle_size < 1`.
        """
        src_dir = Path(canonical_dir)
        if not src_dir.exists():
            raise FileNotFoundError(f"Répertoire canonique introuvable : {src_dir}")

        effective_bundle_size = (
            bundle_size if bundle_size is not None else self.config.bundle_defaults.bundle_size
        )
        if effective_bundle_size < 1:
            raise ValueError(f"bundle_size doit être >= 1, reçu : {effective_bundle_size}")

        ns = namespace_from_url(self.config.namespace_url)
        ref_index = ReferenceIndex()
        quarantine: list[FhirQuarantineRecord] = []
        unapproved_terms = _load_unapproved_terms(src_dir)

        # Chargement des 9 tables canoniques
        facility_rows = _read_parquet_rows(src_dir / "facility.parquet")
        patient_rows = _read_parquet_rows(src_dir / "patients.parquet")
        encounter_rows = _read_parquet_rows(src_dir / "encounters.parquet")
        condition_rows = _read_parquet_rows(src_dir / "conditions.parquet")
        observation_rows = _read_parquet_rows(src_dir / "observations.parquet")
        pregnancy_rows = _read_parquet_rows(src_dir / "pregnancy.parquet")
        medication_rows = _read_parquet_rows(src_dir / "medications.parquet")
        immunization_rows = _read_parquet_rows(src_dir / "immunizations.parquet")
        aggregate_rows = _read_parquet_rows(src_dir / "aggregate_indicators.parquet")

        # Exécution ordonnée des 10 mappers
        org_recs, org_q = map_organizations(facility_rows, ref_index, self.config)
        loc_recs, loc_q = map_locations(facility_rows, ref_index, self.config)
        pat_recs, pat_q, patient_genders = map_patients(patient_rows, ref_index, self.config)
        enc_recs, enc_q = map_encounters(encounter_rows, ref_index, self.config)
        cond_recs, cond_q = map_conditions(
            condition_rows,
            ref_index,
            self.config,
            patient_genders=patient_genders,
            unapproved_terms=unapproved_terms,
        )
        obs_recs, obs_q = map_observations(observation_rows, ref_index, self.config)
        proc_recs, proc_q = map_procedures(
            pregnancy_rows,
            ref_index,
            self.config,
            patient_genders=patient_genders,
        )
        med_recs, med_q = map_medications(
            medication_rows,
            ref_index,
            self.config,
            unapproved_terms=unapproved_terms,
        )
        imm_recs, imm_q = map_immunizations(immunization_rows, ref_index, self.config)
        mr_recs, mr_q = map_measure_reports(aggregate_rows, ref_index, self.config)

        quarantine.extend(
            org_q + loc_q + pat_q + enc_q + cond_q + obs_q + proc_q + med_q + imm_q + mr_q
        )

        # Index patient pour la validation croisée INV-02
        patient_context: dict[str, dict[str, Any]] = {}
        for p_rec in pat_recs:
            patient_context[p_rec.fhir_id] = p_rec.resource
            patient_context[f"Patient/{p_rec.fhir_id}"] = p_rec.resource

        raw_clinical = (
            org_recs
            + loc_recs
            + pat_recs
            + enc_recs
            + cond_recs
            + obs_recs
            + proc_recs
            + med_recs
            + imm_recs
        )
        valid_clinical, q_val_clin, ig_valid_c, ig_invalid_c = self._validate_records(
            raw_clinical, validate_ig=validate_ig, patient_context=patient_context
        )
        valid_mr, q_val_mr, _, _ = self._validate_records(
            mr_recs, validate_ig=False, patient_context=patient_context
        )
        quarantine.extend(q_val_clin + q_val_mr)

        # Tri topologique strict des ressources cliniques
        sorted_clinical = sort_resources_topologically(valid_clinical, self.config.dependency_order)
        sorted_mr = sort_resources_topologically(valid_mr, self.config.aggregate_resource_types)

        # Audit d'intégrité référentielle (0 référence brisée)
        final_index = ReferenceIndex()
        for rec in sorted_clinical + sorted_mr:
            final_index.register(rec.resource_type, rec.fhir_id, rec.fhir_id)
        ref_audit = final_index.audit_resources([r.resource for r in sorted_clinical + sorted_mr])

        # Assemblage des Bundles transactionnels validés via fhir.resources.R4B
        req_method = self.config.bundle_defaults.request_method
        clinical_bundles = assemble_transaction_bundles(
            sorted_clinical,
            bundle_size=effective_bundle_size,
            request_method=req_method,
            namespace=ns,
            prefix="clinical",
        )
        mr_bundles = assemble_transaction_bundles(
            sorted_mr,
            bundle_size=effective_bundle_size,
            request_method=req_method,
            namespace=ns,
            prefix="measure_report",
        )

        # Compteurs par type de ressource
        counts: dict[str, int] = {}
        for rec in sorted_clinical + sorted_mr:
            counts[rec.resource_type] = counts.get(rec.resource_type, 0) + 1

        output_files: list[Path] = []
        manifest_sha256 = ""

        if not dry_run:
            out_path = Path(output_dir)
            bundles_dir = out_path / "bundles"
            mr_dir = out_path / "measure_reports"
            bundles_dir.mkdir(parents=True, exist_ok=True)
            mr_dir.mkdir(parents=True, exist_ok=True)

            # Nettoyage idempotent des anciens JSON de lots avant réécriture
            for old_file in list(bundles_dir.glob("*.json")) + list(mr_dir.glob("*.json")):
                old_file.unlink()

            file_hashes: dict[str, str] = {}
            index_rows: list[dict[str, Any]] = []

            for idx, bundle in enumerate(clinical_bundles, start=1):
                rel_name = f"bundles/bundle_{idx:04d}.json"
                target = out_path / rel_name
                raw_bytes = _canonical_json_bytes(bundle)
                target.write_bytes(raw_bytes)
                file_hashes[rel_name] = hashlib.sha256(raw_bytes).hexdigest()
                output_files.append(target)

                chunk = sorted_clinical[
                    (idx - 1) * effective_bundle_size : idx * effective_bundle_size
                ]
                for rec in chunk:
                    index_rows.append(
                        {
                            "resource_type": rec.resource_type,
                            "fhir_id": rec.fhir_id,
                            "profile_url": rec.profile_url,
                            "source_entity": rec.source_entity,
                            "source_id": rec.traceability.source_id,
                            "source_file": rec.traceability.source_file,
                            "source_row": rec.traceability.source_row,
                            "ingested_at": rec.traceability.ingested_at,
                            "content_hash": rec.traceability.content_hash,
                            "bundle_file": rel_name,
                        }
                    )

            for idx, bundle in enumerate(mr_bundles, start=1):
                rel_name = f"measure_reports/measure_report_bundle_{idx:04d}.json"
                target = out_path / rel_name
                raw_bytes = _canonical_json_bytes(bundle)
                target.write_bytes(raw_bytes)
                file_hashes[rel_name] = hashlib.sha256(raw_bytes).hexdigest()
                output_files.append(target)

                chunk = sorted_mr[(idx - 1) * effective_bundle_size : idx * effective_bundle_size]
                for rec in chunk:
                    index_rows.append(
                        {
                            "resource_type": rec.resource_type,
                            "fhir_id": rec.fhir_id,
                            "profile_url": rec.profile_url,
                            "source_entity": rec.source_entity,
                            "source_id": rec.traceability.source_id,
                            "source_file": rec.traceability.source_file,
                            "source_row": rec.traceability.source_row,
                            "ingested_at": rec.traceability.ingested_at,
                            "content_hash": rec.traceability.content_hash,
                            "bundle_file": rel_name,
                        }
                    )

            index_path = out_path / "fhir_resource_index.parquet"
            _write_resource_index_parquet(index_rows, index_path)
            output_files.append(index_path)

            quarantine_path = Path(quarantine_dir) / "fhir_transform_quarantine.parquet"
            _write_quarantine_parquet(quarantine, quarantine_path)

            manifest_payload: dict[str, Any] = {
                "config_version": self.config.version,
                "bundle_size": effective_bundle_size,
                "request_method": req_method,
                "counts_by_resource_type": dict(sorted(counts.items())),
                "total_clinical_resources": len(sorted_clinical),
                "total_measure_reports": len(sorted_mr),
                "clinical_bundle_count": len(clinical_bundles),
                "measure_report_bundle_count": len(mr_bundles),
                "quarantine_count": len(quarantine),
                "total_references": ref_audit.total_references,
                "broken_references": len(ref_audit.broken_references),
                "files_sha256": dict(sorted(file_hashes.items())),
            }
            manifest_bytes = _canonical_json_bytes(manifest_payload)
            manifest_path = out_path / "generation_manifest.json"
            manifest_path.write_bytes(manifest_bytes)
            manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
            output_files.append(manifest_path)

        logger.info(
            "Transformation FHIR R4 terminée : %d cliniques (%d bundles), %d MeasureReports (%d bundles), "
            "%d quarantaines, %d références brisées.",
            len(sorted_clinical),
            len(clinical_bundles),
            len(sorted_mr),
            len(mr_bundles),
            len(quarantine),
            len(ref_audit.broken_references),
        )

        return FhirGenerationSummary(
            counts_by_resource_type=counts,
            total_clinical_resources=len(sorted_clinical),
            total_measure_reports=len(sorted_mr),
            clinical_bundle_count=len(clinical_bundles),
            measure_report_bundle_count=len(mr_bundles),
            quarantine_count=len(quarantine),
            reference_audit=ref_audit,
            ig_validated_count=ig_valid_c,
            ig_invalid_count=ig_invalid_c,
            output_files=sorted(output_files),
            manifest_sha256=manifest_sha256,
            dry_run=dry_run,
        )


def run_fhir_transform_pipeline(
    canonical_dir: Path = DEFAULT_CANONICAL_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    quarantine_dir: Path = DEFAULT_QUARANTINE_DIR,
    config_path: Path = DEFAULT_FHIR_MAPPING_CONFIG_PATH,
    bundle_size: int | None = None,
    validate_ig: bool = True,
    dry_run: bool = False,
) -> FhirGenerationSummary:
    """Point d'entrée fonctionnel du pipeline de transformation Canonique -> FHIR R4."""
    pipeline = FhirTransformPipeline(config_path=config_path)
    return pipeline.run(
        canonical_dir=canonical_dir,
        output_dir=output_dir,
        quarantine_dir=quarantine_dir,
        bundle_size=bundle_size,
        validate_ig=validate_ig,
        dry_run=dry_run,
    )
