"""Tests d'intégration automatisés OpenHIE, OpenHIM, HAPI FHIR et DHIS2 (Étape 14).

Exécution 100 % hors-ligne via FastAPI `TestClient` (sous-classe de `httpx.Client`).
Vérifie l'ensemble des critères de validation de l'Étape 14 (`technique.md`) :
1. Accès refusé sans authentification via OpenHIM (HTTP 401 Unauthorized) ;
2. Chargement transactionnel ordonné des 4 composants OpenHIE (TS -> FR -> CR -> SHR) ;
3. Requêtes de lecture unitaire et de recherche FHIR (Patient, Condition, Location, ConceptMap) ;
4. Relance idempotente sans aucun doublon ;
5. Double mode ADR D-06 (`--use-openhim` et `--direct-hapi`) ;
6. Exports DHIS2 conformes (`dataValueSets` JSON + IHE ADX XML) testés sur mock DHIS2 ;
7. Garde-fou interdisant toute écriture sur `play.dhis2.org`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.cli import app as cli_app
from src.loading import (
    FhirTransactionLoader,
    LoadConfig,
    LoadMode,
    build_openhim_auth_headers,
    create_mock_dhis2_app,
    create_mock_openhie_app,
    export_measure_reports_to_dhis2,
    load_openhim_channel_definition,
    load_openhim_client_definition,
    push_dhis2_adx,
    push_dhis2_data_value_sets,
    validate_adx_xml,
    validate_dhis2_data_value_sets,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
runner = CliRunner()


def _prepare_mini_validated_dir(tmp_path: Path) -> Path:
    """Crée un sous-ensemble minimal de Bundles validés couvrant FR, CR, SHR et MeasureReport."""
    val_dir = tmp_path / "validated"
    bundles_dir = val_dir / "bundles"
    mr_dir = val_dir / "measure_reports"
    bundles_dir.mkdir(parents=True)
    mr_dir.mkdir(parents=True)

    # Phase 1 : Registre des Formations (Organization + Location)
    (bundles_dir / "bundle_0001.json").write_text(
        json.dumps(
            {
                "resourceType": "Bundle",
                "id": "b-fr-01",
                "type": "transaction",
                "entry": [
                    {
                        "fullUrl": "urn:uuid:org-chu-so",
                        "resource": {
                            "resourceType": "Organization",
                            "id": "org-chu-so",
                            "active": True,
                            "name": "CHU Sylvanus Olympio",
                            "identifier": [
                                {
                                    "system": "http://interop-sante.gouv.tg/fhir/sid/district",
                                    "value": "TG-LOM-DS1",
                                }
                            ],
                        },
                        "request": {"method": "PUT", "url": "Organization/org-chu-so"},
                    },
                    {
                        "fullUrl": "urn:uuid:loc-chu-so",
                        "resource": {
                            "resourceType": "Location",
                            "id": "loc-chu-so",
                            "status": "active",
                            "name": "CHU Sylvanus Olympio",
                            "type": [
                                {
                                    "coding": [
                                        {
                                            "system": "http://interop-sante.gouv.tg/fhir/cs/facility-category",
                                            "code": "CHU",
                                        }
                                    ]
                                }
                            ],
                            "managingOrganization": {"reference": "Organization/org-chu-so"},
                        },
                        "request": {"method": "PUT", "url": "Location/loc-chu-so"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Phase 2 : Registre Client (Patient MPI)
    (bundles_dir / "bundle_0002.json").write_text(
        json.dumps(
            {
                "resourceType": "Bundle",
                "id": "b-cr-01",
                "type": "transaction",
                "entry": [
                    {
                        "fullUrl": "urn:uuid:pat-mpi-01",
                        "resource": {
                            "resourceType": "Patient",
                            "id": "pat-mpi-01",
                            "identifier": [
                                {
                                    "system": "http://interop-sante.gouv.tg/fhir/sid/patient-mpi",
                                    "value": "TG-MPI-0001",
                                }
                            ],
                            "gender": "female",
                            "birthDate": "1995-05-12",
                        },
                        "request": {"method": "PUT", "url": "Patient/pat-mpi-01"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # Phase 3 : Dossier Clinique Partagé (Encounter + Condition)
    (bundles_dir / "bundle_0003.json").write_text(
        json.dumps(
            {
                "resourceType": "Bundle",
                "id": "b-shr-01",
                "type": "transaction",
                "entry": [
                    {
                        "fullUrl": "urn:uuid:enc-01",
                        "resource": {
                            "resourceType": "Encounter",
                            "id": "enc-01",
                            "status": "finished",
                            "class": {
                                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                                "code": "AMB",
                            },
                            "subject": {"reference": "Patient/pat-mpi-01"},
                            "serviceProvider": {"reference": "Organization/org-chu-so"},
                        },
                        "request": {"method": "PUT", "url": "Encounter/enc-01"},
                    },
                    {
                        "fullUrl": "urn:uuid:cond-01",
                        "resource": {
                            "resourceType": "Condition",
                            "id": "cond-01",
                            "clinicalStatus": {
                                "coding": [
                                    {
                                        "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                                        "code": "active",
                                    }
                                ]
                            },
                            "code": {
                                "coding": [
                                    {
                                        "system": "http://hl7.org/fhir/sid/icd-10",
                                        "code": "B50.9",
                                        "display": "Paludisme",
                                    }
                                ]
                            },
                            "subject": {"reference": "Patient/pat-mpi-01"},
                            "encounter": {"reference": "Encounter/enc-01"},
                        },
                        "request": {"method": "PUT", "url": "Condition/cond-01"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Phase 4 : MeasureReport DHIS2 agrégé
    (mr_dir / "measure_report_bundle_0001.json").write_text(
        json.dumps(
            {
                "resourceType": "Bundle",
                "id": "b-mr-01",
                "type": "transaction",
                "entry": [
                    {
                        "fullUrl": "urn:uuid:mr-01",
                        "resource": {
                            "resourceType": "MeasureReport",
                            "id": "mr-01",
                            "status": "complete",
                            "type": "summary",
                            "measure": "http://interop-sante.gouv.tg/fhir/Measure/dhis2-monthly-district-indicators",
                            "subject": {"reference": "Organization/org-chu-so"},
                            "period": {
                                "start": "2025-01-01T00:00:00Z",
                                "end": "2025-01-31T23:59:59Z",
                            },
                            "group": [
                                {
                                    "code": {
                                        "coding": [
                                            {
                                                "system": "http://interop-sante.gouv.tg/fhir/cs/dhis2-indicators",
                                                "code": "DE_MALARIA_U5",
                                            }
                                        ]
                                    },
                                    "population": [{"count": 48}],
                                    "measureScore": {"value": 48.0},
                                }
                            ],
                        },
                        "request": {"method": "PUT", "url": "MeasureReport/mr-01"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    return val_dir


class TestOpenHIMConfigurationAndSecurity:
    """Tests de configuration OpenHIM et de refus d'accès sans authentification (HTTP 401)."""

    def test_openhim_declarative_channel_and_client_files_valid(self) -> None:
        channel = load_openhim_channel_definition(
            PROJECT_ROOT / "docker" / "openhim" / "openhim-channel-fhir.json"
        )
        assert channel["urlPattern"] == "^/fhir(/.*)?$"
        assert channel["authType"] == "private"
        assert "togo-fhir-pipeline" in channel["allow"]
        assert channel["routes"][0]["host"] == "hapi-fhir"

        client = load_openhim_client_definition(
            PROJECT_ROOT / "docker" / "openhim" / "openhim-client-pipeline.json",
            client_password="test-secret-password",
        )
        assert client["clientID"] == "togo-fhir-pipeline"
        assert len(client["passwordHash"]) == 128  # SHA-512 hex

        headers = build_openhim_auth_headers(
            username="root@openhim.org",
            password="dev",
            salt="abcd",
            ts_iso="2026-12-15T23:00:00Z",
            auth_salt="1234",
        )
        assert set(headers.keys()) == {"auth-username", "auth-ts", "auth-salt", "auth-token"}

    def test_openhim_rejects_unauthenticated_and_wrong_credentials_with_401(
        self, tmp_path: Path
    ) -> None:
        """Critère Étape 14 : accès refusé sans authentification via OpenHIM."""
        mock_app = create_mock_openhie_app()
        client = TestClient(mock_app)

        # 1. Sans authentification
        cfg_no_auth = LoadConfig(
            mode=LoadMode.OPENHIM,
            endpoint="http://testserver/openhim/fhir",
        )
        loader_no_auth = FhirTransactionLoader(config=cfg_no_auth, client=client)
        healthy, detail = loader_no_auth.check_server_health()
        assert healthy is False
        assert "401" in detail

        read_resp = loader_no_auth.read_resource("Patient", "pat-mpi-01")
        assert read_resp.status_code == 401

        val_dir = _prepare_mini_validated_dir(tmp_path)
        summary_no_auth = loader_no_auth.load_all(
            validated_dir=val_dir,
            include_terminology=False,
        )
        assert summary_no_auth.bundles_failed == summary_no_auth.bundles_sent
        assert summary_no_auth.resources_loaded == 0

        # 2. Avec mauvais mot de passe
        cfg_bad = LoadConfig(
            mode=LoadMode.OPENHIM,
            endpoint="http://testserver/openhim/fhir",
            username="togo-fhir-pipeline",
            password="wrong-password",
        )
        loader_bad = FhirTransactionLoader(config=cfg_bad, client=client)
        assert loader_bad.search_resources("Patient").status_code == 401


class TestOpenHIEEndToEndIntegration:
    """Tests d'intégration OpenHIE : chargement ordonné, recherche, lecture et relance idempotente."""

    def test_ordered_load_search_read_and_idempotent_reload_via_openhim(
        self, tmp_path: Path
    ) -> None:
        mock_app = create_mock_openhie_app()
        client = TestClient(mock_app)
        val_dir = _prepare_mini_validated_dir(tmp_path)

        cfg = LoadConfig(
            mode=LoadMode.OPENHIM,
            endpoint="http://testserver/openhim/fhir",
            username="togo-fhir-pipeline",
            password="openhim-dev-secret",
        )
        loader = FhirTransactionLoader(config=cfg, client=client)

        # 1. GET /metadata en R4
        ok, detail = loader.check_server_health()
        assert ok is True
        assert "4.0.1" in detail

        # 2. Premier chargement ordonné (TS -> FR -> CR -> SHR -> MeasureReport)
        audit_path = tmp_path / "load_audit_log.json"
        s1 = loader.load_all(
            validated_dir=val_dir,
            terminology_dir=PROJECT_ROOT / "terminology",
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
            include_terminology=True,
            include_measure_reports=True,
            audit_log_path=audit_path,
        )
        assert s1.bundles_failed == 0
        assert s1.terminology_resources_loaded >= 12
        assert s1.bundles_succeeded == 4
        assert s1.resources_loaded == 6
        assert audit_path.exists()

        # Vérifier l'ordre strict des phases OpenHIE dans le journal d'audit
        phases_seen = [e.phase for e in s1.audit_entries]
        assert phases_seen.index("terminology_service") < phases_seen.index("facility_registry")
        assert phases_seen.index("facility_registry") < phases_seen.index("client_registry")
        assert phases_seen.index("client_registry") < phases_seen.index("shared_health_record")
        assert phases_seen.index("shared_health_record") < phases_seen.index("measure_reports")

        # 3. Vérifier la journalisation dans OpenHIM Core
        tx_resp = client.get("/openhim/transactions")
        assert tx_resp.status_code == 200
        assert len(tx_resp.json()) >= 16

        # 4. Requêtes de lecture unitaire et de recherche
        pat_read = loader.read_resource("Patient", "pat-mpi-01")
        assert pat_read.status_code == 200
        assert pat_read.json()["gender"] == "female"

        pat_search = loader.search_resources("Patient", {"identifier": "TG-MPI-0001"})
        assert pat_search.status_code == 200
        assert pat_search.json()["total"] == 1

        cond_search = loader.search_resources("Condition", {"patient": "Patient/pat-mpi-01"})
        assert cond_search.status_code == 200
        assert cond_search.json()["total"] == 1
        assert cond_search.json()["entry"][0]["resource"]["code"]["coding"][0]["code"] == "B50.9"

        loc_search = loader.search_resources("Location", {"type": "CHU"})
        assert loc_search.status_code == 200
        assert loc_search.json()["total"] == 1

        cm_search = loader.search_resources("ConceptMap")
        assert cm_search.status_code == 200
        assert cm_search.json()["total"] >= 5

        counts_after_run1 = {rt: len(bucket) for rt, bucket in mock_app.state.store.items()}

        # 5. Relance idempotente sans doublon
        s2 = loader.load_all(
            validated_dir=val_dir,
            terminology_dir=PROJECT_ROOT / "terminology",
            ig_dir=PROJECT_ROOT / "ig" / "fsh-generated" / "resources",
            include_terminology=True,
            include_measure_reports=True,
        )
        assert s2.bundles_failed == 0
        counts_after_run2 = {rt: len(bucket) for rt, bucket in mock_app.state.store.items()}
        assert counts_after_run2 == counts_after_run1

    def test_direct_hapi_mode_bypasses_openhim(self, tmp_path: Path) -> None:
        mock_app = create_mock_openhie_app()
        client = TestClient(mock_app)
        val_dir = _prepare_mini_validated_dir(tmp_path)

        cfg_direct = LoadConfig(
            mode=LoadMode.DIRECT_HAPI,
            endpoint="http://testserver/fhir",
        )
        loader = FhirTransactionLoader(config=cfg_direct, client=client)
        summary = loader.load_all(validated_dir=val_dir, include_terminology=False)
        assert summary.bundles_failed == 0
        assert summary.resources_loaded == 6
        assert len(mock_app.state.openhim_transactions) == 0


class TestDHIS2ExportAndMockIngestion:
    """Tests d'export DHIS2 (dataValueSets JSON + IHE ADX XML) et ingestion sur mock DHIS2."""

    def test_export_and_push_dhis2_json_and_adx_from_real_validated_measure_reports(
        self, tmp_path: Path
    ) -> None:
        validated_dir = PROJECT_ROOT / "data" / "gold" / "fhir" / "validated"
        if not (validated_dir / "measure_reports").exists():
            pytest.skip("data/gold/fhir/validated/measure_reports/ non généré localement")

        out1 = tmp_path / "dhis2_run1"
        out2 = tmp_path / "dhis2_run2"
        s1 = export_measure_reports_to_dhis2(validated_dir=validated_dir, output_dir=out1)
        s2 = export_measure_reports_to_dhis2(validated_dir=validated_dir, output_dir=out2)

        assert s1.data_values_count == 5280
        assert s1.districts_count == 44
        assert s1.periods_count == 12
        assert s1.indicators_count == 10
        assert s1.json_valid is True
        assert s1.adx_valid is True

        # Idempotence bit-à-bit des exports JSON et ADX XML
        assert (
            hashlib.sha256(s1.json_path.read_bytes()).hexdigest()
            == hashlib.sha256(s2.json_path.read_bytes()).hexdigest()
        )
        assert (
            hashlib.sha256(s1.adx_xml_path.read_bytes()).hexdigest()
            == hashlib.sha256(s2.adx_xml_path.read_bytes()).hexdigest()
        )

        # Envoi contre le mock DHIS2 (Run 1 = imported 5280, Run 2 = updated 5280 sans doublon)
        dhis2_app = create_mock_dhis2_app()
        dhis2_client = TestClient(dhis2_app)

        r1 = push_dhis2_data_value_sets(
            json_path=s1.json_path,
            endpoint="http://testserver",
            username="dhis2-bot",
            password="dhis2-dev-secret",
            client=dhis2_client,
        )
        assert r1["status"] == "SUCCESS"
        assert r1["importCount"]["imported"] == 5280
        assert r1["importCount"]["updated"] == 0

        r2 = push_dhis2_data_value_sets(
            json_path=s1.json_path,
            endpoint="http://testserver",
            username="dhis2-bot",
            password="dhis2-dev-secret",
            client=dhis2_client,
        )
        assert r2["status"] == "SUCCESS"
        assert r2["importCount"]["imported"] == 0
        assert r2["importCount"]["updated"] == 5280

        r_adx = push_dhis2_adx(
            adx_xml_path=s1.adx_xml_path,
            endpoint="http://testserver",
            username="dhis2-bot",
            password="dhis2-dev-secret",
            client=dhis2_client,
        )
        assert r_adx["status"] == "SUCCESS"
        assert r_adx["format"] == "ADX"

    def test_dhis2_push_blocks_public_demo_server(self, tmp_path: Path) -> None:
        sample = tmp_path / "dvs.json"
        sample.write_text(
            json.dumps(
                {
                    "dataValues": [
                        {
                            "dataElement": "DE_1",
                            "period": "202501",
                            "orgUnit": "TG-LOM-DS1",
                            "value": "10",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="interdite"):
            push_dhis2_data_value_sets(sample, endpoint="https://play.dhis2.org/demo")

    def test_inv04_rejects_patient_data_in_dhis2_exports(self) -> None:
        ok_j, errs_j = validate_dhis2_data_value_sets(
            {
                "dataValues": [
                    {
                        "dataElement": "DE_1",
                        "period": "202501",
                        "orgUnit": "Patient/TG-MPI-123",
                        "value": "1",
                    }
                ]
            }
        )
        assert ok_j is False
        assert any("INV-04" in e for e in errs_j)

        ok_x, errs_x = validate_adx_xml(
            '<adx xmlns="urn:ihe:qrph:adx:2015"><group orgUnit="TG-MPI-123" period="2025-01-01/P1M">'
            '<dataValue dataElement="DE_1" value="1"/></group></adx>'
        )
        assert ok_x is False
        assert any("INV-04" in e for e in errs_x)


class TestCLILoadAndExportDhis2:
    """Tests CLI Typer sur `pipeline fhir load` et `pipeline fhir export-dhis2`."""

    def test_cli_fhir_load_dry_run_exits_zero(self) -> None:
        res = runner.invoke(cli_app, ["fhir", "load", "--dry-run"])
        assert res.exit_code == 0, res.output
        assert "OpenHIM" in res.output

    def test_cli_fhir_load_strict_unreachable_server_fails(self) -> None:
        res = runner.invoke(
            cli_app,
            ["fhir", "load", "--endpoint", "http://127.0.0.1:1/fhir", "--strict"],
        )
        assert res.exit_code != 0

    def test_cli_fhir_export_dhis2_generates_files(self, tmp_path: Path) -> None:
        validated_dir = PROJECT_ROOT / "data" / "gold" / "fhir" / "validated"
        if not (validated_dir / "measure_reports").exists():
            pytest.skip("data/gold/fhir/validated/measure_reports/ non généré localement")

        out_dir = tmp_path / "cli_dhis2"
        res = runner.invoke(
            cli_app,
            [
                "fhir",
                "export-dhis2",
                "--validated-dir",
                str(validated_dir),
                "--output-dir",
                str(out_dir),
            ],
        )
        assert res.exit_code == 0, res.output
        assert (out_dir / "dhis2_data_value_sets.json").exists()
        assert (out_dir / "dhis2_adx_report.xml").exists()
