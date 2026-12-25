"""Tests automatisés de l'ETL FHIR R4 vers OMOP CDM 5.4 (Étape 15).

Vérifie :
- DDL OMOP CDM 5.4 (PostgreSQL `cdm54`/`vocab` + initialisation DuckDB 16 tables) ;
- Mapping complet sur les 158 Bundles validés (`data/gold/fhir/validated/`) :
  * égalité stricte des comptes OMOP vs comptes FHIR attendus ;
  * intégrité référentielle complète (0 clé étrangère orpheline sur 16 contrôles SQL) ;
  * vaccination `TogoImmunization` -> `DRUG_EXPOSURE` avec `drug_type_concept_id = 32827` ;
  * option `immunization_procedure_trace=True` ajoutant la trace dans `PROCEDURE_OCCURRENCE` ;
  * étanchéité absolue `INV-04` : 0 `MeasureReport` dans les tables cliniques OMOP,
    5 280 indicateurs isolés dans `gold_dhis2_indicators.parquet` sans identifiant patient ;
  * affectation explicite du concept `0` aux codes non appariés + publication du `% concept 0` ;
  * idempotence bit-à-bit sur 2 exécutions consécutives ;
- Commandes CLI Typer `pipeline omop init` et `pipeline omop transform`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

from src.cli import app as cli_app
from src.omop_etl import (
    OmopVocabularyLookup,
    init_duckdb_omop_schema,
    load_omop_mapping_config,
    load_postgres_ddl_sql,
    run_omop_etl_pipeline,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
runner = CliRunner()


class TestOmopDdlAndVocabulary:
    """Tests du DDL OMOP CDM 5.4 et du résolveur de vocabulaires Athena."""

    def test_postgres_ddl_declares_cdm54_and_vocab_schemas(self) -> None:
        ddl_path = PROJECT_ROOT / "docker" / "postgres" / "omop_cdm_54_ddl.sql"
        if not ddl_path.exists():
            pytest.skip("DDL OMOP CDM 5.4 non généré localement")
        ddl = load_postgres_ddl_sql(ddl_path)
        for required_table in (
            "vocab.concept",
            "vocab.concept_relationship",
            "cdm54.location",
            "cdm54.care_site",
            "cdm54.cdm_source",
            "cdm54.person",
            "cdm54.observation_period",
            "cdm54.visit_occurrence",
            "cdm54.condition_occurrence",
            "cdm54.measurement",
            "cdm54.observation",
            "cdm54.drug_exposure",
            "cdm54.procedure_occurrence",
        ):
            assert required_table in ddl

    def test_duckdb_schema_init_creates_all_16_tables(self, tmp_path: Path) -> None:
        db_file = tmp_path / "test_omop.duckdb"
        tables = init_duckdb_omop_schema(db_path=db_file, drop_existing=True)
        assert len(tables) == 16
        assert "cdm54.person" in tables
        assert "cdm54.drug_exposure" in tables
        assert "vocab.concept" in tables

    def test_vocabulary_lookup_resolves_standard_and_assigns_concept_zero(self) -> None:
        vocab_dir = PROJECT_ROOT / "data" / "terminology_cache"
        fallback_sample = PROJECT_ROOT / "terminology" / "sample_vocabularies.parquet"
        if not vocab_dir.exists() and not fallback_sample.exists():
            pytest.skip("Vocabulaire Athena non généré localement")
        vocab = OmopVocabularyLookup.load(
            vocab_dir=PROJECT_ROOT / "data" / "terminology_cache",
            fallback_sample=PROJECT_ROOT / "terminology" / "sample_vocabularies.parquet",
        )
        # Paludisme CIM-10 B50.9 -> concept standard SNOMED Malaria 435308
        malaria = vocab.resolve_code("ICD10", "B50.9", fallback_domain="Condition")
        assert malaria.standard_concept_id == 435308
        assert malaria.source_concept_id == 4158563

        # Code inconnu -> concept 0 (jamais deviné)
        unknown = vocab.resolve_code("ICD10", "ZZZ-UNKNOWN-999", fallback_domain="Condition")
        assert unknown.standard_concept_id == 0
        assert unknown.source_concept_id == 0
        assert unknown.source_code == "ZZZ-UNKNOWN-999"


class TestOmopEtlEndToEnd:
    """Tests de l'ETL complet sur les 158 Bundles FHIR validés et les cas limites."""

    def test_e2e_fhir_to_omop_integrity_counts_dhis2_isolation_and_idempotence(
        self, tmp_path: Path
    ) -> None:
        validated_dir = PROJECT_ROOT / "data" / "gold" / "fhir" / "validated"
        if not (validated_dir / "bundles").exists():
            pytest.skip("data/gold/fhir/validated/bundles/ non généré localement")

        out1, rep1 = tmp_path / "omop1", tmp_path / "rep1"
        out2, rep2 = tmp_path / "omop2", tmp_path / "rep2"

        s1 = run_omop_etl_pipeline(
            validated_dir=validated_dir,
            output_dir=out1,
            vocab_dir=PROJECT_ROOT / "data" / "terminology_cache",
            report_dir=rep1,
            target="duckdb",
        )
        s2 = run_omop_etl_pipeline(
            validated_dir=validated_dir,
            output_dir=out2,
            vocab_dir=PROJECT_ROOT / "data" / "terminology_cache",
            report_dir=rep2,
            target="duckdb",
        )

        # 1. Comptes OMOP == comptes FHIR attendus
        assert s1.counts_match is True
        assert s1.table_counts["person"] == 1000
        assert s1.table_counts["observation_period"] == 1000
        assert s1.table_counts["care_site"] == 185
        assert s1.table_counts["visit_occurrence"] == 1302
        assert s1.table_counts["condition_occurrence"] == 1302
        assert s1.table_counts["measurement"] + s1.table_counts["observation"] == 1758
        assert s1.table_counts["drug_exposure"] == 1607  # 1302 med + 305 immunizations
        assert s1.table_counts["procedure_occurrence"] == 12

        # 2. Intégrité référentielle complète (0 orphelin sur 16 FK)
        assert s1.referential_integrity.is_clean is True
        assert s1.referential_integrity.total_orphans == 0
        assert len(s1.referential_integrity.checks) == 16

        # 3. Vaccinations dans DRUG_EXPOSURE avec drug_type_concept_id = 32827
        drugs_tbl = pq.read_table(out1 / "drug_exposure.parquet")
        assert set(drugs_tbl["drug_type_concept_id"].to_pylist()) == {32827}

        # 4. Étanchéité stricte INV-04 : agrégats DHIS2 isolés hors OMOP clinique
        assert s1.dhis2_leaked_in_clinical == 0
        assert s1.dhis2_isolated_count == 5280
        assert s1.dhis2_parquet_path is not None and s1.dhis2_parquet_path.exists()
        dhis2_tbl = pq.read_table(s1.dhis2_parquet_path)
        assert dhis2_tbl.num_rows == 5280
        assert "person_id" not in dhis2_tbl.column_names
        assert "patient_id" not in dhis2_tbl.column_names

        # 5. Publication du % de concept 0 par domaine
        assert len(s1.concept_metrics) == 5
        assert s1.report_md_path is not None and s1.report_md_path.exists()
        assert s1.report_json_path is not None and s1.report_json_path.exists()

        # 6. Idempotence bit-à-bit sur les rapports JSON et fichiers Parquet
        assert (
            hashlib.sha256(s1.report_json_path.read_bytes()).hexdigest()
            == hashlib.sha256(
                s2.report_json_path.read_bytes()  # type: ignore[union-attr]
            ).hexdigest()
        )
        assert (
            hashlib.sha256((out1 / "person.parquet").read_bytes()).hexdigest()
            == hashlib.sha256((out2 / "person.parquet").read_bytes()).hexdigest()
        )
        assert (
            hashlib.sha256((out1 / "gold_dhis2_indicators.parquet").read_bytes()).hexdigest()
            == hashlib.sha256((out2 / "gold_dhis2_indicators.parquet").read_bytes()).hexdigest()
        )

    def test_unmapped_clinical_code_gets_concept_zero_and_immunization_proc_trace(
        self, tmp_path: Path
    ) -> None:
        mini_val = tmp_path / "mini_validated"
        (mini_val / "bundles").mkdir(parents=True)
        (mini_val / "measure_reports").mkdir(parents=True)

        (mini_val / "bundles" / "bundle_0001.json").write_text(
            json.dumps(
                {
                    "resourceType": "Bundle",
                    "id": "b-mini",
                    "type": "transaction",
                    "entry": [
                        {
                            "resource": {
                                "resourceType": "Patient",
                                "id": "p1",
                                "gender": "female",
                                "birthDate": "1995-03-10",
                            }
                        },
                        {
                            "resource": {
                                "resourceType": "Encounter",
                                "id": "e1",
                                "status": "finished",
                                "class": {"code": "AMB"},
                                "subject": {"reference": "Patient/p1"},
                                "period": {"start": "2025-04-01T08:00:00Z"},
                            }
                        },
                        {
                            "resource": {
                                "resourceType": "Condition",
                                "id": "c-unmapped",
                                "subject": {"reference": "Patient/p1"},
                                "encounter": {"reference": "Encounter/e1"},
                                "code": {
                                    "coding": [
                                        {
                                            "system": "http://interop-sante.gouv.tg/fhir/cs/local-clinical-terms",
                                            "code": "A-REVOIR",
                                            "display": "Syndrome inconnu X99",
                                        }
                                    ],
                                    "text": "Syndrome inconnu X99",
                                },
                            }
                        },
                        {
                            "resource": {
                                "resourceType": "Immunization",
                                "id": "imm1",
                                "status": "completed",
                                "patient": {"reference": "Patient/p1"},
                                "encounter": {"reference": "Encounter/e1"},
                                "occurrenceDateTime": "2025-04-01T08:15:00Z",
                                "vaccineCode": {
                                    "coding": [
                                        {
                                            "system": "http://interop-sante.gouv.tg/fhir/cs/pev-vaccines",
                                            "code": "PENTA",
                                        }
                                    ]
                                },
                            }
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        summary = run_omop_etl_pipeline(
            validated_dir=mini_val,
            output_dir=tmp_path / "out",
            report_dir=tmp_path / "rep",
            immunization_procedure_trace=True,
        )
        assert summary.counts_match is True
        assert summary.referential_integrity.is_clean is True

        cond_m = next(m for m in summary.concept_metrics if m.domain == "Condition")
        assert cond_m.concept_zero_rows == 1
        assert cond_m.concept_zero_rate == 100.0
        assert "A-REVOIR" in cond_m.unmapped_source_values

        # Trace optionnelle d'immunisation dans PROCEDURE_OCCURRENCE
        assert summary.table_counts["drug_exposure"] == 1
        assert summary.table_counts["procedure_occurrence"] == 1


class TestCLIOmopCommands:
    """Tests CLI Typer pour `pipeline omop init` et `pipeline omop transform`."""

    def test_omop_init_duckdb_custom_path(self, tmp_path: Path) -> None:
        db_path = tmp_path / "cli_omop.duckdb"
        res = runner.invoke(
            cli_app,
            ["omop", "init", "--target", "duckdb", "--duckdb-path", str(db_path)],
        )
        assert res.exit_code == 0, res.output
        assert db_path.exists()

    def test_omop_transform_dry_run(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "omop_dry"
        validated_dir = PROJECT_ROOT / "data" / "gold" / "fhir" / "validated"
        if not validated_dir.exists():
            pytest.skip("Bundles FHIR validés non générés localement")
        res = runner.invoke(
            cli_app,
            [
                "omop",
                "transform",
                "--validated-dir",
                str(PROJECT_ROOT / "data" / "gold" / "fhir" / "validated"),
                "--output-dir",
                str(out_dir),
                "--dry-run",
            ],
        )
        assert res.exit_code == 0, res.output
        assert not out_dir.exists()
        assert "CONFORME" in res.output

    def test_omop_config_loader_validates_yaml(self) -> None:
        config_path = PROJECT_ROOT / "config" / "omop_mapping_rules.yaml"
        if not config_path.exists():
            pytest.skip("Config OMOP mapping non générée localement")
        cfg = load_omop_mapping_config(config_path)
        assert cfg.type_concepts["immunization_drug_type"] == 32827
        assert cfg.gender_concepts["male"] == 8507
        assert cfg.gender_concepts["female"] == 8532
