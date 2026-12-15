"""Orchestrateur principal de validation officielle HL7, filtrage et quarantaine (Étape 13)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Literal

from src.ig.validator import ResourceValidator
from src.validation.hl7_runner import (
    DEFAULT_IG_RESOURCES_DIR,
    DEFAULT_VALIDATOR_JAR,
    is_hl7_validator_available,
    validate_bundle_local,
    validate_bundle_with_hl7,
)
from src.validation.quarantine import (
    filter_bundle_and_collect_rejections,
    write_rejection_registry,
)
from src.validation.recovery import (
    compute_recovery_metrics,
    generate_validation_reports,
)
from src.validation.schemas import (
    BundleValidationResult,
    RejectionRecord,
    ValidationRunSummary,
)

logger = logging.getLogger(__name__)

DEFAULT_INPUT_DIR: Path = Path("data/gold/fhir")
DEFAULT_VALIDATED_DIR: Path = Path("data/gold/fhir/validated")
DEFAULT_QUARANTINE_DIR: Path = Path("data/quarantine")
DEFAULT_TRUTH_DIR: Path = Path("data/truth")
DEFAULT_REPORT_DIR: Path = Path("docs/reports")


def _discover_bundle_files(input_dir: Path) -> list[tuple[Path, str]]:
    """Recense de façon déterministe tous les fichiers Bundle JSON à valider."""
    base = Path(input_dir)
    found: list[tuple[Path, str]] = []

    bundles_sub = base / "bundles"
    mr_sub = base / "measure_reports"
    if bundles_sub.exists() or mr_sub.exists():
        if bundles_sub.exists():
            for p in sorted(bundles_sub.glob("*.json")):
                found.append((p, f"bundles/{p.name}"))
        if mr_sub.exists():
            for p in sorted(mr_sub.glob("*.json")):
                found.append((p, f"measure_reports/{p.name}"))
    else:
        for p in sorted(base.glob("*.json")):
            if p.name != "generation_manifest.json":
                found.append((p, p.name))
    return found


def _build_global_patient_context(
    bundle_files: list[tuple[Path, str]],
) -> dict[str, dict[str, Any]]:
    """Construit l'index global des ressources `Patient` inter-Bundles pour le contrôle INV-02."""
    context: dict[str, dict[str, Any]] = {}
    for path, _ in bundle_files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        entries = data.get("entry")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            res = entry.get("resource") if isinstance(entry, dict) else None
            if isinstance(res, dict) and res.get("resourceType") == "Patient" and res.get("id"):
                pid = str(res["id"])
                context[pid] = res
                context[f"Patient/{pid}"] = res
    return context


class FhirValidationEngine:
    """Moteur d'orchestration de la validation officielle HL7 / IG Togo et de la quarantaine."""

    def __init__(
        self,
        validator_jar: Path = DEFAULT_VALIDATOR_JAR,
        ig_dir: Path = DEFAULT_IG_RESOURCES_DIR,
        fhir_version: str = "4.0.1",
        timeout: int = 300,
    ) -> None:
        self.validator_jar: Path = Path(validator_jar)
        self.ig_dir: Path = Path(ig_dir)
        self.fhir_version: str = fhir_version
        self.timeout: int = timeout

    def _resolve_engine(
        self,
        engine: Literal["auto", "hl7", "local"],
        strict: bool,
    ) -> Literal["hl7_java", "togo_ig_local"]:
        """Détermine le moteur de validation effectif sans jamais masquer l'absence du JAR."""
        hl7_ready = is_hl7_validator_available(self.validator_jar)
        if engine == "hl7":
            if not hl7_ready:
                raise FileNotFoundError(
                    f"Validateur officiel HL7 Java indisponible (java ou {self.validator_jar} absent)."
                )
            return "hl7_java"
        if engine == "local":
            return "togo_ig_local"
        if hl7_ready:
            return "hl7_java"
        if strict:
            raise FileNotFoundError(
                f"Mode strict activé mais {self.validator_jar} est introuvable."
            )
        logger.warning(
            "Validateur HL7 Java (%s) absent : exécution avec le moteur hors-ligne togo_ig_local.",
            self.validator_jar,
        )
        return "togo_ig_local"

    def run(
        self,
        input_dir: Path = DEFAULT_INPUT_DIR,
        output_dir: Path = DEFAULT_VALIDATED_DIR,
        quarantine_dir: Path = DEFAULT_QUARANTINE_DIR,
        truth_dir: Path = DEFAULT_TRUTH_DIR,
        report_dir: Path | None = DEFAULT_REPORT_DIR,
        engine: Literal["auto", "hl7", "local"] = "auto",
        strict: bool = False,
        dry_run: bool = False,
    ) -> ValidationRunSummary:
        """Valide tous les Bundles, filtre les erreurs en quarantaine et calcule la récupération."""
        src_dir = Path(input_dir)
        if not src_dir.exists():
            raise FileNotFoundError(f"Répertoire des Bundles FHIR introuvable : {src_dir}")

        selected_engine = self._resolve_engine(engine=engine, strict=strict)
        bundle_files = _discover_bundle_files(src_dir)
        ig_validator = (
            ResourceValidator(profiles_dir=self.ig_dir)
            if selected_engine == "togo_ig_local"
            else None
        )
        patient_context = (
            _build_global_patient_context(bundle_files)
            if selected_engine == "togo_ig_local"
            else {}
        )

        validated_bundles_to_write: list[tuple[str, dict[str, Any]]] = []
        validated_resources: list[dict[str, Any]] = []
        all_rejections: list[RejectionRecord] = []
        bundle_results: list[BundleValidationResult] = []

        total_resources_scanned = 0
        total_valid_resources = 0
        total_quarantined_resources = 0

        for path, rel_label in bundle_files:
            try:
                bundle_data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                bundle_data = {}

            if selected_engine == "hl7_java":
                res = validate_bundle_with_hl7(
                    bundle_path=path,
                    validator_jar=self.validator_jar,
                    ig_dir=self.ig_dir,
                    bundle_file_label=rel_label,
                    fhir_version=self.fhir_version,
                    timeout=self.timeout,
                )
            else:
                res = validate_bundle_local(
                    bundle_path=path,
                    ig_dir=self.ig_dir,
                    validator=ig_validator,
                    patient_context=patient_context,
                    bundle_file_label=rel_label,
                )

            bundle_results.append(res)
            total_resources_scanned += res.total_entries
            total_valid_resources += res.valid_entries
            total_quarantined_resources += res.error_entries

            clean_bundle, rejs = filter_bundle_and_collect_rejections(
                bundle_data=bundle_data,
                bundle_file=rel_label,
                validation_result=res,
            )
            all_rejections.extend(rejs)

            if clean_bundle is not None:
                validated_bundles_to_write.append((rel_label, clean_bundle))
                for entry in clean_bundle.get("entry", []):
                    if isinstance(entry, dict) and isinstance(entry.get("resource"), dict):
                        validated_resources.append(entry["resource"])

        error_count = sum(r.error_count for r in bundle_results)
        warning_count = sum(r.warning_count for r in bundle_results)
        info_count = sum(r.information_count for r in bundle_results)

        rejection_parquet: Path | None = None
        rejection_jsonl: Path | None = None
        final_written = 0

        if not dry_run:
            out_path = Path(output_dir)
            out_path.mkdir(parents=True, exist_ok=True)
            for sub in (out_path / "bundles", out_path / "measure_reports"):
                if sub.exists():
                    for old_json in sub.glob("*.json"):
                        old_json.unlink()

            for rel_label, bundle_payload in validated_bundles_to_write:
                target = out_path / rel_label
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(bundle_payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                final_written += 1

            rejection_parquet, rejection_jsonl = write_rejection_registry(
                all_rejections, Path(quarantine_dir)
            )
        else:
            final_written = len(validated_bundles_to_write)

        (
            recovery_metrics,
            overall_recovery,
            overall_accounted,
            dhis2_val,
            dhis2_truth,
        ) = compute_recovery_metrics(
            validated_resources=validated_resources,
            validation_rejections=all_rejections,
            truth_dir=Path(truth_dir),
            quarantine_dir=Path(quarantine_dir),
        )

        summary = ValidationRunSummary(
            engine_used=selected_engine,
            bundles_scanned=len(bundle_files),
            total_resources_scanned=total_resources_scanned,
            valid_resources_count=total_valid_resources,
            quarantined_resources_count=total_quarantined_resources,
            error_count=error_count,
            warning_count=warning_count,
            information_count=info_count,
            final_bundles_written=final_written,
            recovery_metrics=recovery_metrics,
            overall_recovery_rate=overall_recovery,
            overall_accounted_rate=overall_accounted,
            dhis2_indicators_validated=dhis2_val,
            dhis2_indicators_truth=dhis2_truth,
            rejection_parquet_path=rejection_parquet,
            rejection_jsonl_path=rejection_jsonl,
            dry_run=dry_run,
        )

        if not dry_run and report_dir is not None:
            md_path, json_path = generate_validation_reports(
                summary=summary,
                rejections=all_rejections,
                report_dir=Path(report_dir),
            )
            summary.report_md_path = md_path
            summary.report_json_path = json_path

        logger.info(
            "Validation FHIR terminée (moteur=%s) : %d Bundles, %d valides, %d quarantaines, "
            "récupération=%.2f%% (expliqué=%.2f%%).",
            selected_engine,
            summary.bundles_scanned,
            summary.valid_resources_count,
            summary.quarantined_resources_count,
            summary.overall_recovery_rate,
            summary.overall_accounted_rate,
        )
        return summary


def run_fhir_validation_pipeline(
    input_dir: Path = DEFAULT_INPUT_DIR,
    output_dir: Path = DEFAULT_VALIDATED_DIR,
    quarantine_dir: Path = DEFAULT_QUARANTINE_DIR,
    truth_dir: Path = DEFAULT_TRUTH_DIR,
    ig_dir: Path = DEFAULT_IG_RESOURCES_DIR,
    report_dir: Path | None = DEFAULT_REPORT_DIR,
    validator_jar: Path = DEFAULT_VALIDATOR_JAR,
    engine: Literal["auto", "hl7", "local"] = "auto",
    strict: bool = False,
    dry_run: bool = False,
) -> ValidationRunSummary:
    """Point d'entrée fonctionnel du pipeline de validation officielle et quarantaine (Étape 13)."""
    runner = FhirValidationEngine(validator_jar=validator_jar, ig_dir=ig_dir)
    return runner.run(
        input_dir=input_dir,
        output_dir=output_dir,
        quarantine_dir=quarantine_dir,
        truth_dir=truth_dir,
        report_dir=report_dir,
        engine=engine,
        strict=strict,
        dry_run=dry_run,
    )
