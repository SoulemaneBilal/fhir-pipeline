"""Tests automatisés de sécurité, d'analyse de secrets, d'accès HAPI protégé et du journal d'accès (Étape 19)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from src.cli import app
from src.loading.mock_openhie import create_mock_openhie_app
from src.security import (
    TamperEvidentAccessLogger,
    scan_repository_secrets,
    validate_security_environment,
    verify_access_log_chain,
)

runner = CliRunner()


def test_live_repository_zero_secrets() -> None:
    """Critère de validation Étape 19 : aucun secret détecté dans le dépôt."""
    report = scan_repository_secrets(Path("."))
    assert report.files_scanned >= 80
    assert report.passed is True, f"Alertes inattendues : {report.findings}"
    assert report.findings_count == 0


def test_secret_scanner_detects_all_secret_types_and_redacts(tmp_path: Path) -> None:
    """Prouve la détection des 5 familles de secrets et le masquage systématique REDACTED."""
    # 1. Fichier .env interdit
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=RealSecretDbPass123!\n", encoding="utf-8")

    # 2. Clé privée, jeton GitHub, URI Postgres avec mot de passe et assignation littérale
    fake_ghp = "ghp_" + ("A1b2C3d4E5" * 4)
    fake_pwd = "UltraSecretHospitalPass99!"
    fake_uri = "postgresql://admin:EmbeddedDbSecret42@db.internal:5432/omop"
    key_header = "-----BEGIN " + "RSA PRIVATE KEY-----"

    (tmp_path / "leaked_config.py").write_text(
        f'KEY_PEM = "{key_header}"\n'
        f'GITHUB_TOKEN = "{fake_ghp}"\n'
        f'DB_URL = "{fake_uri}"\n'
        f'password = "{fake_pwd}"\n',
        encoding="utf-8",
    )

    out_json = tmp_path / "scan_out.json"
    report = scan_repository_secrets(
        tmp_path,
        use_git_ls_files=False,
        include_tests=True,
        output_json_path=out_json,
    )

    assert report.passed is False
    rule_ids = {f.rule_id for f in report.findings}
    assert {"SEC-FILE-001", "SEC-KEY-001", "SEC-TOK-001", "SEC-URI-001", "SEC-CRED-001"} <= rule_ids

    # Aucun secret brut ne doit figurer dans le rapport JSON
    serialized = out_json.read_text(encoding="utf-8")
    assert fake_ghp not in serialized
    assert fake_pwd not in serialized
    assert "EmbeddedDbSecret42" not in serialized
    assert "***REDACTED***" in serialized


def test_env_guard_development_vs_production() -> None:
    """Vérifie que les gabarits CHANGE_ME_DEV_ONLY_* sont bloqués en production."""
    dev_res = validate_security_environment(
        env={},
        env_file=Path(".env.example"),
        mode_override="development",
    )
    assert dev_res.passed is True
    assert len(dev_res.warnings) >= 4

    prod_bad = validate_security_environment(
        env={},
        env_file=Path(".env.example"),
        mode_override="production",
    )
    assert prod_bad.passed is False
    assert len(prod_bad.issues) >= 5

    strong_env = {
        "ENVIRONMENT": "production",
        "POSTGRES_PASSWORD": "StrongProdPgSecret_2026_Togo!",
        "OPENHIM_ROOT_PASSWORD": "StrongOpenHimRoot_2026_Togo!",
        "OPENHIM_CLIENT_PASSWORD": "StrongOpenHimClient_2026_Togo!",
        "HAPI_FHIR_AUTH_TOKEN": "StrongHapiBearerToken_2026_Togo!",
        "PSEUDONYMIZATION_SALT": "StrongPseudonymizationSalt_32Bytes_Minimum_Togo_2026!",
    }
    prod_ok = validate_security_environment(env=strong_env, mode_override="production")
    assert prod_ok.passed is True
    assert prod_ok.issues == []


def test_protected_hapi_access_and_tamper_evident_access_log(tmp_path: Path) -> None:
    """Teste la protection HAPI FHIR (401/403/200), le masquage PII et la chaîne SHA-256."""
    log_file = tmp_path / "access_audit.jsonl"
    access_logger = TamperEvidentAccessLogger(log_file)
    secret_token = "hapi-secret-bearer-token-togo-2026"

    mock_app = create_mock_openhie_app(
        protect_direct_hapi=True,
        hapi_tokens={secret_token},
        access_logger=access_logger,
    )
    client = TestClient(mock_app)

    # 1. Accès direct HAPI sans en-tête Authorization -> HTTP 401
    r_no_auth = client.get("/fhir/metadata")
    assert r_no_auth.status_code == 401

    # 2. Accès direct HAPI avec mauvais jeton -> HTTP 403
    r_bad_tok = client.get(
        "/fhir/metadata",
        headers={"Authorization": "Bearer invalid-attacker-token"},
    )
    assert r_bad_tok.status_code == 403

    # 3. Écriture authentifiée -> HTTP 201
    r_put = client.put(
        "/fhir/Patient/pat-sec-1",
        json={"resourceType": "Patient", "id": "pat-sec-1", "gender": "female"},
        headers={"Authorization": f"Bearer {secret_token}"},
    )
    assert r_put.status_code == 201

    # 4. Recherche avec paramètres nominatifs sensibles -> HTTP 200 et masquage dans le journal
    r_search = client.get(
        "/fhir/Patient?identifier=TG-MPI-999888&name=Koudjo&gender=female",
        headers={"Authorization": f"Bearer {secret_token}"},
    )
    assert r_search.status_code == 200

    # Vérification du contenu brut du journal : zéro PII et zéro jeton en clair
    raw_log = log_file.read_text(encoding="utf-8")
    assert "TG-MPI-999888" not in raw_log
    assert "Koudjo" not in raw_log
    assert secret_token not in raw_log
    assert "invalid-attacker-token" not in raw_log
    assert "gender=female" in raw_log
    assert "REDACTED" in raw_log

    entries = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
    assert len(entries) == 4
    assert [e["outcome"] for e in entries] == ["DENIED", "DENIED", "SUCCESS", "SUCCESS"]

    # 5. Vérification cryptographique de la chaîne SHA-256 intacte
    ver_ok = verify_access_log_chain(log_file)
    assert ver_ok.valid is True
    assert ver_ok.entries_checked == 4

    # 6. Altération malveillante de la ligne 2 -> rupture de chaîne immédiatement détectée
    lines = raw_log.splitlines()
    tampered_obj = json.loads(lines[1])
    tampered_obj["status_code"] = 200
    lines[1] = json.dumps(tampered_obj)
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ver_bad = verify_access_log_chain(log_file)
    assert ver_bad.valid is False
    assert ver_bad.broken_at_line == 2


def test_cli_security_subcommands(tmp_path: Path) -> None:
    """Teste les 3 sous-commandes CLI `pipeline security`."""
    scan_json = tmp_path / "secret_scan.json"
    r_scan = runner.invoke(
        app,
        ["security", "scan-secrets", "--output", str(scan_json), "--strict"],
    )
    assert r_scan.exit_code == 0, r_scan.output
    assert scan_json.exists()

    r_env_dev = runner.invoke(
        app,
        ["security", "check-env", "--env-file", ".env.example", "--mode", "development"],
    )
    assert r_env_dev.exit_code == 0, r_env_dev.output

    r_env_prod = runner.invoke(
        app,
        ["security", "check-env", "--env-file", ".env.example", "--mode", "production"],
    )
    assert r_env_prod.exit_code == 1

    log_path = tmp_path / "cli_access.jsonl"
    logger = TamperEvidentAccessLogger(log_path)
    logger.log_event(
        event_type="FHIR_READ",
        actor_id="togo-fhir-pipeline",
        channel="openhim",
        http_method="GET",
        resource_path="/fhir/Patient/123",
        status_code=200,
        outcome="SUCCESS",
    )
    r_log = runner.invoke(
        app,
        ["security", "verify-access-log", "--log-path", str(log_path)],
    )
    assert r_log.exit_code == 0, r_log.output


def test_compliance_note_completeness() -> None:
    """Vérifie la présence et les sections clés de la note de conformité Loi 2019-014 & RGPD."""
    note_path = Path("docs/conformite_protection_donnees.md")
    assert note_path.exists()
    content = note_path.read_text(encoding="utf-8")
    for expected in (
        "AVERTISSEMENT JURIDIQUE",
        "juriste",
        "Loi n° 2019-014",
        "IPDCP",
        "Convention de Malabo",
        "RGPD",
        "Article 32",
        "Article 35",
        "Article 89",
        "HMAC-SHA256",
        "access_audit.jsonl",
    ):
        assert expected in content, (
            f"Mention obligatoire absente de la note de conformité : {expected}"
        )
