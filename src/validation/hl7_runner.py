"""Pilote du validateur officiel HL7 FHIR Java en sous-processus et moteur local IG Togo.

🔒 **SOURCE DE VÉRITÉ** : Le validateur officiel HL7 Java (`validator_cli.jar`, mode `hl7_java`)
constitue la source de vérité de référence pour la conformité FHIR R4 (voir
`docs/architecture_source_of_truth.md`). Le mode `togo_ig_local` (implémentation Python
via `fhir.resources.R4B`) est un **fast check** destiné à la CI et à l'exécution
hors-ligne ; il doit rester cohérent avec le JAR officiel.

Supporte deux modes transparents :
1. `hl7_java` : appelle `java -jar bin/validator_cli.jar` avec `-version 4.0.1`, `-ig` (profils Togo)
   et `-tx n/a` (hors-ligne), puis parse l'`OperationOutcome` JSON officiel.
2. `togo_ig_local` : exécute une validation structurelle `fhir.resources.R4B` + profils IG Togo
   (`ResourceValidator`) sans dépendance réseau ni JAR externe, en classant les messages selon
   le même schéma (`error`, `warning`, `information`).
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from fhir.resources.R4B.bundle import Bundle
from pydantic import ValidationError as PydanticV2ValidationError
from pydantic.v1.error_wrappers import ValidationError as PydanticV1ValidationError

from src.ig.validator import ResourceValidator
from src.validation.schemas import (
    BundleValidationResult,
    IssueSeverity,
    ValidationIssue,
)

logger = logging.getLogger(__name__)

FHIRValidationError = (PydanticV1ValidationError, PydanticV2ValidationError)

DEFAULT_VALIDATOR_JAR: Path = Path("bin/validator_cli.jar")
DEFAULT_IG_RESOURCES_DIR: Path = Path("ig/fsh-generated/resources")

_ENTRY_INDEX_RE = re.compile(r"entry\[(\d+)\]")
_TEXT_ISSUE_RE = re.compile(
    r"^\s*(Fatal|Error|Warning|Information)\s*@\s*([^\s:]+)\s*:\s*(.+)$",
    re.IGNORECASE,
)


def _normalize_severity(raw_severity: str) -> IssueSeverity:
    """Classe toute sévérité HL7 FHIR (`fatal`, `error`, `warning`, `information`) sur 3 niveaux."""
    low = raw_severity.strip().lower()
    if low in {"fatal", "error"}:
        return IssueSeverity.ERROR
    if low == "warning":
        return IssueSeverity.WARNING
    return IssueSeverity.INFORMATION


def _extract_entry_metadata(
    fhir_path: str,
    bundle_data: dict[str, Any],
) -> tuple[int | None, str | None, str | None]:
    """Résout `(entry_index, resource_type, resource_id)` depuis un chemin FHIRPath `Bundle.entry[N]`."""
    match = _ENTRY_INDEX_RE.search(fhir_path)
    if not match:
        return None, None, None
    idx = int(match.group(1))
    entries = bundle_data.get("entry")
    if isinstance(entries, list) and 0 <= idx < len(entries):
        entry = entries[idx]
        if isinstance(entry, dict) and isinstance(entry.get("resource"), dict):
            res = entry["resource"]
            res_type = res.get("resourceType")
            res_id = res.get("id")
            return (
                idx,
                str(res_type) if res_type is not None else None,
                str(res_id) if res_id is not None else None,
            )
    return idx, None, None


def is_hl7_validator_available(validator_jar: Path = DEFAULT_VALIDATOR_JAR) -> bool:
    """Vérifie la disponibilité locale de Java et du JAR officiel `validator_cli.jar`."""
    return bool(shutil.which("java") and Path(validator_jar).exists())


def build_hl7_validator_command(
    bundle_path: Path,
    validator_jar: Path,
    ig_dir: Path,
    outcome_path: Path,
    fhir_version: str = "4.0.1",
) -> list[str]:
    """Construit la ligne de commande officielle HL7 FHIR Validator en mode hors-ligne (`-tx n/a`)."""
    cmd: list[str] = [
        "java",
        "-jar",
        str(Path(validator_jar)),
        str(Path(bundle_path)),
        "-version",
        fhir_version,
    ]
    if Path(ig_dir).exists():
        cmd.extend(["-ig", str(Path(ig_dir))])
    cmd.extend(["-tx", "n/a", "-output", str(Path(outcome_path))])
    return cmd


def parse_operation_outcome(
    outcome_dict: dict[str, Any],
    bundle_file: str,
    bundle_data: dict[str, Any],
) -> list[ValidationIssue]:
    """Parse un objet FHIR `OperationOutcome` (ou `Bundle` d'`OperationOutcome`) en `ValidationIssue`."""
    raw_issues: list[dict[str, Any]] = []
    res_type = outcome_dict.get("resourceType")
    if res_type == "OperationOutcome":
        raw_issues = [i for i in outcome_dict.get("issue", []) if isinstance(i, dict)]
    elif res_type == "Bundle":
        for entry in outcome_dict.get("entry", []):
            res = entry.get("resource") if isinstance(entry, dict) else None
            if isinstance(res, dict) and res.get("resourceType") == "OperationOutcome":
                raw_issues.extend(i for i in res.get("issue", []) if isinstance(i, dict))

    parsed: list[ValidationIssue] = []
    for item in raw_issues:
        severity = _normalize_severity(str(item.get("severity") or "information"))
        code = str(item.get("code") or "processing")
        expressions = item.get("expression") or item.get("location") or []
        fhir_path = (
            str(expressions[0]) if isinstance(expressions, list) and expressions else "Bundle"
        )
        details = item.get("details")
        details_text = details.get("text") if isinstance(details, dict) else None
        message = str(item.get("diagnostics") or details_text or "Message HL7 sans diagnostic")

        entry_idx, entry_rt, entry_id = _extract_entry_metadata(fhir_path, bundle_data)
        parsed.append(
            ValidationIssue(
                severity=severity,
                code=code,
                path=fhir_path,
                message=message,
                bundle_file=bundle_file,
                entry_index=entry_idx,
                resource_type=entry_rt,
                resource_id=entry_id,
            )
        )
    return parsed


def parse_hl7_text_output(
    raw_text: str,
    bundle_file: str,
    bundle_data: dict[str, Any],
) -> list[ValidationIssue]:
    """Parse les messages texte du validateur HL7 lorsque aucun OperationOutcome JSON n'est produit."""
    issues: list[ValidationIssue] = []
    for line in raw_text.splitlines():
        match = _TEXT_ISSUE_RE.match(line)
        if not match:
            continue
        sev = _normalize_severity(match.group(1))
        fhir_path = match.group(2).strip()
        message = match.group(3).strip()
        entry_idx, entry_rt, entry_id = _extract_entry_metadata(fhir_path, bundle_data)
        issues.append(
            ValidationIssue(
                severity=sev,
                code="hl7-cli-text",
                path=fhir_path,
                message=message,
                bundle_file=bundle_file,
                entry_index=entry_idx,
                resource_type=entry_rt,
                resource_id=entry_id,
            )
        )
    return issues


def _summarize_entry_counts(
    bundle_data: dict[str, Any],
    issues: list[ValidationIssue],
) -> tuple[int, int, int]:
    """Calcule `(total_entries, valid_entries, error_entries)` depuis les issues classées."""
    entries = bundle_data.get("entry")
    total_entries = len(entries) if isinstance(entries, list) else 0

    errored_indices: set[int] = set()
    bundle_level_error = False
    for issue in issues:
        if issue.severity != IssueSeverity.ERROR:
            continue
        if issue.entry_index is not None and 0 <= issue.entry_index < total_entries:
            errored_indices.add(issue.entry_index)
        else:
            bundle_level_error = True

    if bundle_level_error and not errored_indices:
        error_entries = total_entries
    else:
        error_entries = len(errored_indices)
    valid_entries = max(0, total_entries - error_entries)
    return total_entries, valid_entries, error_entries


def validate_bundle_with_hl7(
    bundle_path: Path,
    validator_jar: Path = DEFAULT_VALIDATOR_JAR,
    ig_dir: Path = DEFAULT_IG_RESOURCES_DIR,
    bundle_file_label: str | None = None,
    fhir_version: str = "4.0.1",
    timeout: int = 300,
) -> BundleValidationResult:
    """Valide un Bundle JSON en invoquant `validator_cli.jar` en sous-processus."""
    path = Path(bundle_path)
    label = bundle_file_label or path.name

    try:
        bundle_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        issue = ValidationIssue(
            severity=IssueSeverity.ERROR,
            code="io-json-invalid",
            path=label,
            message=f"Impossible de lire ou parser le Bundle JSON : {exc}",
            bundle_file=label,
        )
        return BundleValidationResult(
            bundle_file=label,
            engine="hl7_java",
            total_entries=0,
            valid_entries=0,
            error_entries=0,
            issues=[issue],
            raw_log=str(exc),
        )

    with tempfile.TemporaryDirectory(prefix="hl7_val_") as tmp_dir:
        outcome_path = Path(tmp_dir) / "operation_outcome.json"
        cmd = build_hl7_validator_command(
            bundle_path=path,
            validator_jar=validator_jar,
            ig_dir=ig_dir,
            outcome_path=outcome_path,
            fhir_version=fhir_version,
        )
        logger.info("Invocation validateur HL7 Java : %s", " ".join(cmd))

        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            err_msg = f"Échec d'exécution du validateur HL7 Java : {exc}"
            logger.error(err_msg)
            issue = ValidationIssue(
                severity=IssueSeverity.ERROR,
                code="hl7-runner-failed",
                path="Bundle",
                message=err_msg,
                bundle_file=label,
            )
            total, valid, errored = _summarize_entry_counts(bundle_data, [issue])
            return BundleValidationResult(
                bundle_file=label,
                engine="hl7_java",
                total_entries=total,
                valid_entries=valid,
                error_entries=errored,
                issues=[issue],
                raw_log=err_msg,
            )

        combined_log = "\n".join(
            part for part in (completed.stdout or "", completed.stderr or "") if part.strip()
        )
        issues: list[ValidationIssue] = []

        if outcome_path.exists():
            try:
                outcome_dict = json.loads(outcome_path.read_text(encoding="utf-8"))
                issues = parse_operation_outcome(outcome_dict, label, bundle_data)
            except (OSError, json.JSONDecodeError) as exc:
                issues = [
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="hl7-outcome-parse-error",
                        path="OperationOutcome",
                        message=f"OperationOutcome JSON illisible : {exc}",
                        bundle_file=label,
                    )
                ]
        else:
            issues = parse_hl7_text_output(combined_log, label, bundle_data)
            if completed.returncode != 0 and not any(
                i.severity == IssueSeverity.ERROR for i in issues
            ):
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="hl7-exit-nonzero",
                        path="Bundle",
                        message=(
                            f"Le validateur HL7 a retourné le code {completed.returncode} "
                            "sans OperationOutcome exploitable."
                        ),
                        bundle_file=label,
                    )
                )

    total, valid, errored = _summarize_entry_counts(bundle_data, issues)
    return BundleValidationResult(
        bundle_file=label,
        engine="hl7_java",
        total_entries=total,
        valid_entries=valid,
        error_entries=errored,
        issues=issues,
        raw_log=combined_log,
    )


def validate_bundle_local(
    bundle_path: Path,
    ig_dir: Path = DEFAULT_IG_RESOURCES_DIR,
    validator: ResourceValidator | None = None,
    patient_context: dict[str, dict[str, Any]] | None = None,
    bundle_file_label: str | None = None,
) -> BundleValidationResult:
    """Valide un Bundle JSON hors-ligne via `fhir.resources.R4B` et les profils IG Togo."""
    path = Path(bundle_path)
    label = bundle_file_label or path.name
    ig_validator = validator or ResourceValidator(profiles_dir=ig_dir)

    try:
        bundle_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        issue = ValidationIssue(
            severity=IssueSeverity.ERROR,
            code="io-json-invalid",
            path=label,
            message=f"Bundle JSON illisible : {exc}",
            bundle_file=label,
        )
        return BundleValidationResult(
            bundle_file=label,
            engine="togo_ig_local",
            total_entries=0,
            valid_entries=0,
            error_entries=0,
            issues=[issue],
            raw_log=str(exc),
        )

    issues: list[ValidationIssue] = []
    entries = bundle_data.get("entry")
    if not isinstance(entries, list):
        issues.append(
            ValidationIssue(
                severity=IssueSeverity.ERROR,
                code="bundle-missing-entries",
                path="Bundle.entry",
                message="Le Bundle ne contient aucune liste 'entry' valide.",
                bundle_file=label,
            )
        )
        return BundleValidationResult(
            bundle_file=label,
            engine="togo_ig_local",
            total_entries=0,
            valid_entries=0,
            error_entries=0,
            issues=issues,
            raw_log="Bundle sans liste entry",
        )

    # Validation structurelle globale de l'enveloppe Bundle (type transaction, request, fullUrl)
    try:
        Bundle.parse_obj(
            {
                "resourceType": bundle_data.get("resourceType"),
                "id": bundle_data.get("id"),
                "type": bundle_data.get("type"),
            }
        )
    except FHIRValidationError as exc:
        issues.append(
            ValidationIssue(
                severity=IssueSeverity.ERROR,
                code="bundle-envelope-invalid",
                path="Bundle",
                message=f"Enveloppe Bundle FHIR R4 invalide : {exc}",
                bundle_file=label,
            )
        )

    # Enrichit le contexte patient local avec les Patients du Bundle courant pour INV-02
    merged_patients: dict[str, dict[str, Any]] = dict(patient_context or {})
    for entry in entries:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if isinstance(res, dict) and res.get("resourceType") == "Patient" and res.get("id"):
            pid = str(res["id"])
            merged_patients[pid] = res
            merged_patients[f"Patient/{pid}"] = res

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("resource"), dict):
            issues.append(
                ValidationIssue(
                    severity=IssueSeverity.ERROR,
                    code="bundle-entry-missing-resource",
                    path=f"Bundle.entry[{idx}].resource",
                    message="Entrée de Bundle sans objet 'resource' valide.",
                    bundle_file=label,
                    entry_index=idx,
                )
            )
            continue

        res = entry["resource"]
        res_type = str(res.get("resourceType") or "Unknown")
        res_id = str(res.get("id") or "")

        # Contrôle de l'objet request pour les Transaction Bundles
        if bundle_data.get("type") == "transaction":
            req = entry.get("request")
            if not isinstance(req, dict) or not req.get("method") or not req.get("url"):
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="bundle-transaction-request",
                        path=f"Bundle.entry[{idx}].request",
                        message="Bundle.type='transaction' exige request.method et request.url.",
                        bundle_file=label,
                        entry_index=idx,
                        resource_type=res_type,
                        resource_id=res_id,
                    )
                )

        report = ig_validator.validate_resource(
            res,
            profile_url=None,
            context_patients=merged_patients if merged_patients else None,
        )
        for err in report.errors:
            issues.append(
                ValidationIssue(
                    severity=IssueSeverity.ERROR,
                    code=err.rule_id or "togo-ig-error",
                    path=f"Bundle.entry[{idx}].resource.{err.path}",
                    message=err.message,
                    bundle_file=label,
                    entry_index=idx,
                    resource_type=res_type,
                    resource_id=res_id,
                )
            )
        for warn in report.warnings:
            issues.append(
                ValidationIssue(
                    severity=IssueSeverity.WARNING,
                    code="togo-ig-warning",
                    path=f"Bundle.entry[{idx}].resource",
                    message=warn,
                    bundle_file=label,
                    entry_index=idx,
                    resource_type=res_type,
                    resource_id=res_id,
                )
            )

    total, valid, errored = _summarize_entry_counts(bundle_data, issues)
    if errored == 0:
        issues.append(
            ValidationIssue(
                severity=IssueSeverity.INFORMATION,
                code="validation-passed",
                path="Bundle",
                message=(
                    f"Bundle {label} conforme ({valid}/{total} entrées valides, moteur togo_ig_local)."
                ),
                bundle_file=label,
            )
        )

    return BundleValidationResult(
        bundle_file=label,
        engine="togo_ig_local",
        total_entries=total,
        valid_entries=valid,
        error_entries=errored,
        issues=issues,
        raw_log=f"togo_ig_local: {valid}/{total} entrées valides, {errored} en erreur.",
    )
