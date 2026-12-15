"""Suite complète de tests automatisés pour la validation officielle HL7 et la quarantaine (Étape 13).

Couvre :
- Construction de commande HL7 Java (`-version 4.0.1`, `-ig`, `-tx n/a`, `-output`)
- Parsing d'OperationOutcome HL7 authentiques (fatal/error, warning, information, entry[N])
- Parsing de sortie texte HL7 en repli
- Exécution sous-processus HL7 mockée (nominal, erreurs, timeout, binaire manquant)
- Filtrage d'un Bundle mixte (0 erreur dans la couche finale validée, rejets tracés en Parquet/JSONL)
- Calcul reproductible du taux de récupération face à `data/truth/` (incluant panels composés + quarantaines amont)
- Exécution E2E réelle sur les 158 Bundles de `data/gold/fhir/` et idempotence bit-à-bit
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pyarrow.parquet as pq
import pytest

from src.terminology.uris import (
    URI_LOINC,
    URI_PROFILE_OBSERVATION,
    URI_PROFILE_PATIENT,
    URI_PROFILE_PROCEDURE,
    URI_SNOMED_CT,
    URI_UCUM,
)
from src.validation import (
    FhirValidationEngine,
    IssueSeverity,
    build_hl7_validator_command,
    filter_bundle_and_collect_rejections,
    parse_hl7_text_output,
    parse_operation_outcome,
    run_fhir_validation_pipeline,
    validate_bundle_local,
    validate_bundle_with_hl7,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_mixed_bundle() -> dict[str, Any]:
    """Construit un Bundle transactionnel mixte : 2 entrées valides + 1 Observation sans UCUM + 1 Procedure violant INV-02."""
    return {
        "resourceType": "Bundle",
        "id": "bundle-mixed-test",
        "type": "transaction",
        "entry": [
            {
                "fullUrl": "urn:uuid:pat-male-01",
                "resource": {
                    "resourceType": "Patient",
                    "id": "pat-male-01",
                    "meta": {
                        "profile": [URI_PROFILE_PATIENT],
                        "tag": [
                            {
                                "system": "http://interop-sante.gouv.tg/fhir/cs/traceability",
                                "code": "source-file",
                                "display": "patients.parquet",
                            },
                            {
                                "system": "http://interop-sante.gouv.tg/fhir/cs/traceability",
                                "code": "source-row",
                                "display": "10",
                            },
                            {
                                "system": "http://interop-sante.gouv.tg/fhir/cs/traceability",
                                "code": "content-hash",
                                "display": "abc123",
                            },
                        ],
                    },
                    "identifier": [
                        {
                            "system": "http://interop-sante.gouv.tg/fhir/sid/patient-mpi",
                            "value": "TG-MPI-TEST-01",
                        }
                    ],
                    "gender": "male",
                    "birthDate": "1990-01-10",
                },
                "request": {"method": "PUT", "url": "Patient/pat-male-01"},
            },
            {
                "fullUrl": "urn:uuid:obs-valid-01",
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-valid-01",
                    "meta": {"profile": [URI_PROFILE_OBSERVATION]},
                    "status": "final",
                    "code": {"coding": [{"system": URI_LOINC, "code": "8310-5"}]},
                    "subject": {"reference": "Patient/pat-male-01"},
                    "valueQuantity": {
                        "value": 37.5,
                        "unit": "Cel",
                        "system": URI_UCUM,
                        "code": "Cel",
                    },
                },
                "request": {"method": "PUT", "url": "Observation/obs-valid-01"},
            },
            {
                "fullUrl": "urn:uuid:obs-bad-ucum",
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-bad-ucum",
                    "meta": {
                        "profile": [URI_PROFILE_OBSERVATION],
                        "tag": [
                            {
                                "system": "http://interop-sante.gouv.tg/fhir/cs/traceability",
                                "code": "source-file",
                                "display": "observations.parquet",
                            },
                            {
                                "system": "http://interop-sante.gouv.tg/fhir/cs/traceability",
                                "code": "source-row",
                                "display": "42",
                            },
                            {
                                "system": "http://interop-sante.gouv.tg/fhir/cs/traceability",
                                "code": "content-hash",
                                "display": "hash-obs-42",
                            },
                        ],
                    },
                    "status": "final",
                    "code": {"coding": [{"system": URI_LOINC, "code": "8310-5"}]},
                    "subject": {"reference": "Patient/pat-male-01"},
                    "valueQuantity": {"value": 38.9, "unit": "Celsius"},
                },
                "request": {"method": "PUT", "url": "Observation/obs-bad-ucum"},
            },
            {
                "fullUrl": "urn:uuid:proc-bad-inv02",
                "resource": {
                    "resourceType": "Procedure",
                    "id": "proc-bad-inv02",
                    "meta": {"profile": [URI_PROFILE_PROCEDURE]},
                    "status": "completed",
                    "code": {"coding": [{"system": URI_SNOMED_CT, "code": "11466000"}]},
                    "subject": {"reference": "Patient/pat-male-01"},
                },
                "request": {"method": "PUT", "url": "Procedure/proc-bad-inv02"},
            },
        ],
    }


class TestHL7RunnerAndOperationOutcomeParsing:
    """Tests unitaires du pilote HL7 Java et du parseur d'OperationOutcome."""

    def test_build_hl7_validator_command_contains_required_flags(self, tmp_path: Path) -> None:
        ig_dir = tmp_path / "ig_res"
        ig_dir.mkdir()
        cmd = build_hl7_validator_command(
            bundle_path=tmp_path / "bundle_0001.json",
            validator_jar=tmp_path / "validator_cli.jar",
            ig_dir=ig_dir,
            outcome_path=tmp_path / "outcome.json",
            fhir_version="4.0.1",
        )
        assert cmd[0] == "java"
        assert "-jar" in cmd
        assert "-version" in cmd and "4.0.1" in cmd
        assert "-ig" in cmd and str(ig_dir) in cmd
        assert "-tx" in cmd and "n/a" in cmd
        assert "-output" in cmd

    def test_parse_operation_outcome_classifies_all_3_severities_and_maps_entries(self) -> None:
        bundle = _make_mixed_bundle()
        outcome = {
            "resourceType": "OperationOutcome",
            "issue": [
                {
                    "severity": "fatal",
                    "code": "structure",
                    "diagnostics": "Unité UCUM obligatoire manquante",
                    "expression": [
                        "Bundle.entry[2].resource.ofType(Observation).valueQuantity.system"
                    ],
                },
                {
                    "severity": "warning",
                    "code": "code-invalid",
                    "diagnostics": "CodeSystem externe non résolu hors-ligne (-tx n/a)",
                    "expression": ["Bundle.entry[1].resource.ofType(Observation).code"],
                },
                {
                    "severity": "information",
                    "code": "informational",
                    "diagnostics": "Profil TogoPatient vérifié",
                    "expression": ["Bundle.entry[0].resource.ofType(Patient)"],
                },
            ],
        }
        issues = parse_operation_outcome(outcome, "bundles/bundle_0001.json", bundle)
        assert len(issues) == 3

        assert issues[0].severity == IssueSeverity.ERROR
        assert issues[0].entry_index == 2
        assert issues[0].resource_type == "Observation"
        assert issues[0].resource_id == "obs-bad-ucum"
        assert "valueQuantity.system" in issues[0].path

        assert issues[1].severity == IssueSeverity.WARNING
        assert issues[1].entry_index == 1
        assert issues[1].resource_id == "obs-valid-01"

        assert issues[2].severity == IssueSeverity.INFORMATION
        assert issues[2].entry_index == 0
        assert issues[2].resource_id == "pat-male-01"

    def test_parse_hl7_text_output_fallback(self) -> None:
        bundle = _make_mixed_bundle()
        raw_text = (
            "  Error @ Bundle.entry[2].resource.valueQuantity : System UCUM manquant\n"
            "  Warning @ Bundle.entry[0].resource : Extension optionnelle absente\n"
            "  Information @ Bundle : Validation terminee\n"
        )
        issues = parse_hl7_text_output(raw_text, "bundle_0001.json", bundle)
        assert len(issues) == 3
        assert issues[0].severity == IssueSeverity.ERROR
        assert issues[0].entry_index == 2
        assert issues[1].severity == IssueSeverity.WARNING
        assert issues[2].severity == IssueSeverity.INFORMATION

    @patch("subprocess.run")
    def test_validate_bundle_with_hl7_subprocess_writes_and_parses_outcome(
        self, mock_run: MagicMock, tmp_path: Path
    ) -> None:
        bundle_path = tmp_path / "bundle_0001.json"
        bundle_path.write_text(json.dumps(_make_mixed_bundle()), encoding="utf-8")

        def _fake_hl7(cmd: list[str], **_kwargs: Any) -> MagicMock:
            out_idx = cmd.index("-output") + 1
            Path(cmd[out_idx]).write_text(
                json.dumps(
                    {
                        "resourceType": "OperationOutcome",
                        "issue": [
                            {
                                "severity": "error",
                                "code": "invariant",
                                "diagnostics": "Violation INV-02",
                                "expression": ["Bundle.entry[3].resource.ofType(Procedure)"],
                            },
                            {
                                "severity": "warning",
                                "code": "informational",
                                "diagnostics": "Terminology server disabled",
                                "expression": ["Bundle.entry[1].resource"],
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            return MagicMock(returncode=1, stdout="FAILURE", stderr="")

        mock_run.side_effect = _fake_hl7
        res = validate_bundle_with_hl7(
            bundle_path=bundle_path,
            validator_jar=tmp_path / "validator_cli.jar",
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
        )
        assert res.engine == "hl7_java"
        assert res.total_entries == 4
        assert res.valid_entries == 3
        assert res.error_entries == 1
        assert res.error_count == 1
        assert res.warning_count == 1

    @patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["java"], timeout=10))
    def test_validate_bundle_with_hl7_handles_timeout(
        self, _mock_run: MagicMock, tmp_path: Path
    ) -> None:
        bundle_path = tmp_path / "bundle_timeout.json"
        bundle_path.write_text(json.dumps(_make_mixed_bundle()), encoding="utf-8")
        res = validate_bundle_with_hl7(bundle_path=bundle_path, timeout=10)
        assert res.error_count == 1
        assert res.error_entries == 4


class TestQuarantineFilteringAndRecovery:
    """Tests du filtrage de quarantaine (couche finale 0 erreur) et du taux de récupération."""

    def test_mixed_bundle_filters_errors_to_quarantine_and_keeps_valid_entries(
        self, tmp_path: Path
    ) -> None:
        bundle_data = _make_mixed_bundle()
        bundle_path = tmp_path / "bundle_mixed.json"
        bundle_path.write_text(json.dumps(bundle_data), encoding="utf-8")

        val_res = validate_bundle_local(
            bundle_path=bundle_path,
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
        )
        assert val_res.total_entries == 4
        assert val_res.valid_entries == 2
        assert val_res.error_entries == 2

        clean_bundle, rejections = filter_bundle_and_collect_rejections(
            bundle_data=bundle_data,
            bundle_file="bundles/bundle_mixed.json",
            validation_result=val_res,
        )
        assert clean_bundle is not None
        assert len(clean_bundle["entry"]) == 2
        kept_ids = {e["resource"]["id"] for e in clean_bundle["entry"]}
        assert kept_ids == {"pat-male-01", "obs-valid-01"}

        # Les deux ressources invalides sont expliquées avec chemin + message + traçabilité
        rejected_ids = {r.resource_id for r in rejections}
        assert rejected_ids == {"obs-bad-ucum", "proc-bad-inv02"}
        obs_rej = next(r for r in rejections if r.resource_id == "obs-bad-ucum")
        assert obs_rej.source_file == "observations.parquet"
        assert obs_rej.source_row == 42
        assert obs_rej.content_hash == "hash-obs-42"
        assert "Bundle.entry[2]" in obs_rej.fhir_path

        # Le Bundle filtré revalidé a 0 erreur garantie
        clean_path = tmp_path / "bundle_clean.json"
        clean_path.write_text(json.dumps(clean_bundle), encoding="utf-8")
        reval = validate_bundle_local(
            bundle_path=clean_path,
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
        )
        assert reval.error_count == 0
        assert reval.valid_entries == 2

    def test_strict_hl7_mode_fails_cleanly_when_jar_missing(self, tmp_path: Path) -> None:
        engine = FhirValidationEngine(validator_jar=tmp_path / "missing_validator.jar")
        with pytest.raises(FileNotFoundError):
            engine.run(
                input_dir=PROJECT_ROOT / "data" / "gold" / "fhir",
                output_dir=tmp_path / "validated",
                quarantine_dir=tmp_path / "q",
                truth_dir=PROJECT_ROOT / "data" / "truth",
                report_dir=None,
                engine="hl7",
            )

    def test_e2e_real_gold_fhir_validation_recovery_and_idempotence(self, tmp_path: Path) -> None:
        gold_dir = PROJECT_ROOT / "data" / "gold" / "fhir"
        if not (gold_dir / "bundles").exists() or not list((gold_dir / "bundles").glob("*.json")):
            pytest.skip("data/gold/fhir/bundles/ non généré localement")

        out1, q1, rep1 = tmp_path / "val1", tmp_path / "q1", tmp_path / "rep1"
        out2, q2, rep2 = tmp_path / "val2", tmp_path / "q2", tmp_path / "rep2"

        # Copie la quarantaine canonique amont pour vérifier le taux comptabilisé 100 %
        canon_q = PROJECT_ROOT / "data" / "quarantine" / "canonical_quarantine.parquet"
        for q_dir in (q1, q2):
            q_dir.mkdir(parents=True)
            if canon_q.exists():
                (q_dir / "canonical_quarantine.parquet").write_bytes(canon_q.read_bytes())

        s1 = run_fhir_validation_pipeline(
            input_dir=gold_dir,
            output_dir=out1,
            quarantine_dir=q1,
            truth_dir=PROJECT_ROOT / "data" / "truth",
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
            report_dir=rep1,
            engine="local",
        )
        s2 = run_fhir_validation_pipeline(
            input_dir=gold_dir,
            output_dir=out2,
            quarantine_dir=q2,
            truth_dir=PROJECT_ROOT / "data" / "truth",
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
            report_dir=rep2,
            engine="local",
        )

        # Critères de validation Étape 13
        assert s1.engine_used == "togo_ig_local"
        assert s1.bundles_scanned == 158
        assert s1.final_bundles_written == 158
        assert s1.error_count == 0
        assert s1.quarantined_resources_count == 0
        assert s1.valid_resources_count == 7830
        assert s1.overall_recovery_rate >= 99.0
        assert s1.overall_accounted_rate == 100.0
        assert s1.dhis2_indicators_validated == 5280
        assert s1.dhis2_indicators_truth == 5280

        # Registre des rejets Parquet & JSONL générés (0 rejet)
        assert s1.rejection_parquet_path is not None and s1.rejection_parquet_path.exists()
        assert s1.rejection_jsonl_path is not None and s1.rejection_jsonl_path.exists()
        assert pq.read_table(s1.rejection_parquet_path).num_rows == 0

        # Rapports Markdown et JSON déterministes et identiques bit-à-bit
        assert s1.report_md_path is not None and s1.report_json_path is not None
        assert s2.report_md_path is not None and s2.report_json_path is not None
        h1 = hashlib.sha256(s1.report_json_path.read_bytes()).hexdigest()
        h2 = hashlib.sha256(s2.report_json_path.read_bytes()).hexdigest()
        assert h1 == h2
