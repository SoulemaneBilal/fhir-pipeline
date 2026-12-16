"""Tests automatisés pour les exports IA, contrats Pandera et Datasheet (Étape 17)."""

from __future__ import annotations

import json
import os
import re
from typing import TYPE_CHECKING

import pandas as pd
import pandera.errors
import pytest
from typer.testing import CliRunner

from src.cli import app
from src.export_ai.builder import DEFAULT_OMOP_DUCKDB_PATH, generate_ai_exports
from src.export_ai.contracts import (
    ALL_AI_PANDERA_SCHEMAS,
    PATIENT_FEATURES_SCHEMA,
    VISIT_FEATURES_SCHEMA,
    VISIT_TARGETS_SCHEMA,
)
from src.export_ai.datasheet import generate_ai_datasheet
from src.export_ai.pseudonymizer import (
    DEFAULT_AI_EXPORT_CONFIG_PATH,
    DirectIdentifierLeakError,
    audit_no_direct_identifiers,
    hmac_pseudonymize,
    load_ai_export_config,
    resolve_pseudonymization_salt,
)

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()


def test_pseudonymization_hmac_determinism_and_production_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Vérifie le déterminisme HMAC-SHA256, la sensibilité au sel et le garde-fou production."""
    cfg = load_ai_export_config(DEFAULT_AI_EXPORT_CONFIG_PATH)

    salt_a = "a" * 32
    salt_b = "b" * 32
    p1 = hmac_pseudonymize("person", 42, salt_a)
    p2 = hmac_pseudonymize("person", 42, salt_a)
    p3 = hmac_pseudonymize("person", 42, salt_b)
    v1 = hmac_pseudonymize("visit", 42, salt_a)

    assert p1 == p2
    assert p1 != p3
    assert p1 != v1
    assert re.fullmatch(r"[0-9a-f]{32}", p1) is not None
    assert "42" not in p1 or len(p1) == 32

    # Sel trop court refusé
    with pytest.raises(ValueError, match="32 octets"):
        resolve_pseudonymization_salt(cfg, explicit_salt="too_short")

    # Garde-fou strict en production : sel absent ou sel de dev refusé
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("PSEUDONYMIZATION_SALT", raising=False)
    with pytest.raises(ValueError, match="absente en production"):
        resolve_pseudonymization_salt(cfg)

    monkeypatch.setenv("PSEUDONYMIZATION_SALT", cfg.pseudonymization.dev_fallback_salt)
    with pytest.raises(ValueError, match="strictement interdit"):
        resolve_pseudonymization_salt(cfg)

    # Sel fort 32+ octets en production accepté
    strong_salt = "prod_secret_salt_togo_mshp_2026_strong_key_64bytes"
    monkeypatch.setenv("PSEUDONYMIZATION_SALT", strong_salt)
    resolved, source = resolve_pseudonymization_salt(cfg)
    assert resolved == strong_salt
    assert source == "env"


def test_pandera_contracts_reject_invalid_data() -> None:
    """Prouve que les contrats Pandera (strict=True) rejettent fuites et valeurs aberrantes."""
    valid_target = pd.DataFrame(
        [
            {
                "visit_pseudo_id": "a" * 32,
                "target_hospitalized": 1,
                "target_malaria": 0,
                "target_ira": 1,
                "target_primary_condition_group": "IRA",
            }
        ]
    )
    VISIT_TARGETS_SCHEMA.validate(valid_target)

    # 1. Colonne inattendue (ex. person_id) rejetée par strict=True
    leaked_col = valid_target.assign(person_id=123)
    with pytest.raises((pandera.errors.SchemaError, pandera.errors.SchemaErrors)):
        VISIT_TARGETS_SCHEMA.validate(leaked_col)

    # 2. Pseudonyme non hexadécimal (ex. TG-MPI-...) rejeté
    bad_pseudo = valid_target.assign(visit_pseudo_id="TG-MPI-12345")
    with pytest.raises((pandera.errors.SchemaError, pandera.errors.SchemaErrors)):
        VISIT_TARGETS_SCHEMA.validate(bad_pseudo)

    # 3. Cible binaire hors {0, 1} rejetée
    bad_target = valid_target.assign(target_hospitalized=2)
    with pytest.raises((pandera.errors.SchemaError, pandera.errors.SchemaErrors)):
        VISIT_TARGETS_SCHEMA.validate(bad_target)


def test_privacy_audit_blocks_direct_identifier_leaks() -> None:
    """Prouve que l'auditeur bloque colonnes interdites, motifs MPI/date/district et noms d'établissements."""
    cfg = load_ai_export_config(DEFAULT_AI_EXPORT_CONFIG_PATH)

    # 1. Colonne interdite
    with pytest.raises(DirectIdentifierLeakError):
        audit_no_direct_identifiers(
            {"bad_table": pd.DataFrame([{"person_id": 1, "x": "ok"}])},
            cfg,
        )

    # 2. Valeur contenant un identifiant MPI TG-MPI-...
    with pytest.raises(DirectIdentifierLeakError):
        audit_no_direct_identifiers(
            {"bad_table": pd.DataFrame([{"note": "TG-MPI-5877ab23-3ef5-530b-a482-e433c2cabf53"}])},
            cfg,
        )

    # 3. Valeur contenant une date exacte ISO YYYY-MM-DD
    with pytest.raises(DirectIdentifierLeakError):
        audit_no_direct_identifiers(
            {"bad_table": pd.DataFrame([{"period_label": "2025-07-14"}])},
            cfg,
        )

    # 4. Valeur contenant un code district TG-LOM-DS1
    with pytest.raises(DirectIdentifierLeakError):
        audit_no_direct_identifiers(
            {"bad_table": pd.DataFrame([{"geo": "TG-LOM-DS1"}])},
            cfg,
        )

    # 5. Nom d'établissement réel dans une cellule
    with pytest.raises(DirectIdentifierLeakError):
        audit_no_direct_identifiers(
            {"bad_table": pd.DataFrame([{"label": "CHU Sylvanus Olympio"}])},
            cfg,
            known_facility_names=["CHU Sylvanus Olympio"],
        )


def test_real_omop_export_pandera_zero_direct_ids_and_idempotence(tmp_path: Path) -> None:
    """Validation E2E complète sur l'entrepôt OMOP réel : Pandera, zéro ID direct, séparation features/targets, idempotence."""
    if not DEFAULT_OMOP_DUCKDB_PATH.exists():
        if os.environ.get("STRICT_E2E") == "1":
            pytest.fail(f"Base OMOP introuvable en STRICT_E2E=1 : {DEFAULT_OMOP_DUCKDB_PATH}")
        pytest.skip("Base OMOP locale absente.")

    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"
    test_salt = "unit_test_deterministic_salt_togo_ai_export_2026_32bytes"

    s1 = generate_ai_exports(
        duckdb_path=DEFAULT_OMOP_DUCKDB_PATH,
        output_dir=out1,
        export_format="parquet",
        with_csv_mirror=True,
        explicit_salt=test_salt,
    )
    s2 = generate_ai_exports(
        duckdb_path=DEFAULT_OMOP_DUCKDB_PATH,
        output_dir=out2,
        export_format="parquet",
        with_csv_mirror=True,
        explicit_salt=test_salt,
    )

    assert len(s1.artifacts) == 10
    assert all(a.pandera_validated for a in s1.artifacts)
    assert s1.privacy_audit is not None and s1.privacy_audit.passed

    # 1. Idempotence bit-à-bit SHA-256 sur tous les Parquet et CSV miroirs
    sha1 = {a.table_name: (a.parquet_sha256, a.csv_sha256) for a in s1.artifacts}
    sha2 = {a.table_name: (a.parquet_sha256, a.csv_sha256) for a in s2.artifacts}
    assert sha1 == sha2

    # 2. Relecture disque et re-validation Pandera de tous les fichiers Parquet + CSV miroirs
    cfg = load_ai_export_config(DEFAULT_AI_EXPORT_CONFIG_PATH)
    forbidden_cols = {c.lower() for c in cfg.forbidden_columns}

    for art in s1.artifacts:
        assert art.parquet_path is not None and art.parquet_path.exists()
        df_pq = pd.read_parquet(art.parquet_path)
        ALL_AI_PANDERA_SCHEMAS[art.table_name].validate(df_pq, lazy=True)

        # Aucune colonne interdite dans les fichiers persistés
        assert forbidden_cols.isdisjoint({c.lower() for c in df_pq.columns})

        # Scan texte brut contre tout identifiant direct (MPI, FAC, district, date exacte, CHU)
        for col in df_pq.select_dtypes(include=["object", "string"]).columns:
            vals = df_pq[col].dropna().astype(str).tolist()
            for v in vals:
                assert "TG-MPI-" not in v
                assert "TG-FAC-" not in v
                assert "CHU Sylvanus" not in v
                assert re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", v) is None

        if art.csv_path is not None:
            assert art.csv_path.exists()
            df_csv = pd.read_csv(art.csv_path)
            assert len(df_csv) == len(df_pq)
            assert list(df_csv.columns) == list(df_pq.columns)

    # 3. Séparation stricte variables explicatives / cibles (0 fuite de cible)
    vf = pd.read_parquet(out1 / "visit_features.parquet")
    vt = pd.read_parquet(out1 / "visit_targets.parquet")
    pf = pd.read_parquet(out1 / "patient_features.parquet")
    pt = pd.read_parquet(out1 / "patient_targets.parquet")

    VISIT_FEATURES_SCHEMA.validate(vf)
    PATIENT_FEATURES_SCHEMA.validate(pf)

    assert len(pf) == 1000 and len(pt) == 1000
    assert len(vf) == 1302 and len(vt) == 1302
    assert set(vf["visit_pseudo_id"]) == set(vt["visit_pseudo_id"])
    assert set(pf["patient_pseudo_id"]) == set(pt["patient_pseudo_id"])
    assert not any(c.startswith("target_") for c in vf.columns)
    assert not any(c.startswith("target_") for c in pf.columns)
    assert set(vf.columns) & set(vt.columns) == {"visit_pseudo_id"}
    assert set(pf.columns) & set(pt.columns) == {"patient_pseudo_id"}

    # Le manifeste ne contient JAMAIS la valeur brute du sel
    assert s1.manifest_path is not None
    manifest_txt = s1.manifest_path.read_text(encoding="utf-8")
    assert test_salt not in manifest_txt
    manifest = json.loads(manifest_txt)
    assert manifest["privacy_audit"]["passed"] is True

    # 4. Datasheet complète (7 sections Gebru et al., distributions réelles, biais, usages déconseillés)
    ds_out, ds_copy = generate_ai_datasheet(
        ai_dir=out1,
        output_path=out1 / "DATASHEET.md",
        docs_copy_path=tmp_path / "docs_copy" / "ai_datasheet.md",
    )
    assert ds_out.exists()
    assert ds_copy is not None and ds_copy.exists()
    ds_text = ds_out.read_text(encoding="utf-8")
    assert ds_text == ds_copy.read_text(encoding="utf-8")
    for required_section in (
        "## 1. Motivation et Origine Synthétique",
        "## 2. Composition et Séparation Variables Explicatives / Cibles",
        "## 3. Distributions Épidémiologiques Togolaises",
        "## 4. Pseudonymisation, Généralisation et Mesures de Confidentialité",
        "## 5. Limites et Biais Connus",
        "## 6. Usages Recommandés et Usages Déconseillés",
        "## 7. Maintenance, Gouvernance et Licences",
        "VAL-005",
        "1000",
        "1302",
        "DQD-PLAU-002",
        "Loi togolaise n° 2019-014",
    ):
        assert required_section in ds_text, (
            f"Section ou mention manquante dans DATASHEET.md : {required_section}"
        )


def test_cli_export_ai_generate_and_datasheet(tmp_path: Path) -> None:
    """Teste les commandes CLI `pipeline export-ai generate` (--dry-run et réel) et `datasheet`."""
    if not DEFAULT_OMOP_DUCKDB_PATH.exists():
        pytest.skip("Base OMOP locale absente.")

    out_dir = tmp_path / "cli_ai"
    ds_path = out_dir / "DATASHEET.md"
    docs_copy = tmp_path / "ai_datasheet_copy.md"

    # 1. --dry-run
    r_dry = runner.invoke(
        app,
        ["export-ai", "generate", "--output-dir", str(out_dir), "--dry-run"],
    )
    assert r_dry.exit_code == 0, r_dry.output
    assert not (out_dir / "patient_features.parquet").exists()

    # 2. Génération complète Parquet + miroir CSV
    r_gen = runner.invoke(
        app,
        ["export-ai", "generate", "--output-dir", str(out_dir)],
    )
    assert r_gen.exit_code == 0, r_gen.output
    assert (out_dir / "patient_features.parquet").exists()
    assert (out_dir / "patient_features.csv").exists()
    assert (out_dir / "visit_targets.parquet").exists()
    assert (out_dir / "omop_tables" / "person_pseudo.parquet").exists()

    # 3. Génération Datasheet
    r_ds = runner.invoke(
        app,
        [
            "export-ai",
            "datasheet",
            "--ai-dir",
            str(out_dir),
            "--output",
            str(ds_path),
            "--docs-copy",
            str(docs_copy),
        ],
    )
    assert r_ds.exit_code == 0, r_ds.output
    assert ds_path.exists() and docs_copy.exists()
