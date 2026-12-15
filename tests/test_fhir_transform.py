"""Suite complète de tests automatisés pour le mapping vers FHIR R4 (Étape 12).

Couvre :
- Configuration déclarative YAML (`config/fhir_mapping_rules.yaml`)
- Identifiants déterministes UUID v5 et `ReferenceIndex` (0 référence brisée)
- Les 10 mappers dédiés par ressource (Organization, Location, Patient MPI, Encounter,
  Condition + non-promotion 'à revoir', Observation numérique/codée/composée PAS+PAD,
  Procedure + INV-02, MedicationRequest, Immunization + inv-imm-dose, MeasureReport + INV-04)
- Assemblage de Transaction Bundles triés topologiquement et validés via `fhir.resources.R4B`
- Quarantaine non-bloquante sur enregistrements corrompus
- Idempotence bit-à-bit (SHA-256 rigoureusement identiques sur 2 exécutions)
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fhir.resources.R4B import construct_fhir_element
from fhir.resources.R4B.bundle import Bundle

from src.fhir_transform import (
    FhirTransformPipeline,
    ReferenceIndex,
    assemble_transaction_bundles,
    deterministic_fhir_id,
    load_fhir_mapping_config,
    run_fhir_transform_pipeline,
    sort_resources_topologically,
)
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
from src.terminology.uris import (
    URI_CS_LOCAL_TERMS,
    URI_LOINC,
    URI_PATIENT_LOCAL,
    URI_PATIENT_MPI,
    URI_UCUM,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _base_trace(row_idx: int = 1, source_file: str = "unit.parquet") -> dict[str, Any]:
    return {
        "source_file": source_file,
        "source_row": row_idx,
        "source_id": f"src-{row_idx}",
        "ingested_at": dt.datetime(2025, 6, 1, 8, 0, tzinfo=dt.UTC),
        "content_hash": hashlib.sha256(f"{source_file}:{row_idx}".encode()).hexdigest(),
    }


def _sample_facility_row() -> dict[str, Any]:
    return {
        **_base_trace(1, "facility.parquet"),
        "facility_id": "fac-chu-01",
        "facility_code": "TG-FAC-CHU-01",
        "name": "CHU Sylvanus Olympio",
        "category": "CHU",
        "district_code": "TG-LOM-DS1",
        "district_name": "District Sanitaire N°1",
        "region_code": "TG-LOM",
        "region_name": "Grand Lomé",
        "country_code": "TG",
        "is_active": True,
        "latitude": 6.136,
        "longitude": 1.212,
    }


class TestConfigAndDeterministicIds:
    """Tests sur la configuration YAML et le déterminisme UUID v5."""

    def test_load_declarative_yaml_config(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        assert config.version == "1.0.0"
        assert config.dependency_order[0] == "Organization"
        assert config.dependency_order.index("Location") < config.dependency_order.index(
            "Encounter"
        )
        assert config.dependency_order.index("Patient") < config.dependency_order.index("Encounter")
        assert config.dependency_order.index("Encounter") < config.dependency_order.index(
            "Condition"
        )
        assert config.bundle_defaults.request_method == "PUT"
        assert "blood_pressure_panel" in config.composite_observations

    def test_deterministic_fhir_id_is_stable_and_distinct_per_type(self) -> None:
        id1 = deterministic_fhir_id("Patient", "TG-MPI-001")
        id2 = deterministic_fhir_id("Patient", "TG-MPI-001")
        id_other = deterministic_fhir_id("Encounter", "TG-MPI-001")
        assert id1 == id2
        assert id1 != id_other
        assert len(id1) == 36

    def test_deterministic_fhir_id_rejects_empty_inputs(self) -> None:
        with pytest.raises(ValueError):
            deterministic_fhir_id("", "key")
        with pytest.raises(ValueError):
            deterministic_fhir_id("Patient", "   ")

    def test_reference_index_detects_broken_references(self) -> None:
        idx = ReferenceIndex()
        pat_ref = idx.register("Patient", "mpi-1", "11111111-1111-5111-8111-111111111111")
        ok_enc = {
            "resourceType": "Encounter",
            "id": "e1",
            "subject": {"reference": pat_ref},
        }
        bad_enc = {
            "resourceType": "Encounter",
            "id": "e2",
            "subject": {"reference": "Patient/missing-id"},
        }
        audit_ok = idx.audit_resources([ok_enc])
        assert audit_ok.is_clean is True
        assert audit_ok.resolved_references == 1

        audit_bad = idx.audit_resources([ok_enc, bad_enc])
        assert audit_bad.is_clean is False
        assert len(audit_bad.broken_references) == 1
        assert audit_bad.broken_references[0].target_reference == "Patient/missing-id"


class TestResourceMappersUnit:
    """Tests unitaires nominaux et cas limites pour chacun des 10 mappers FHIR R4."""

    def test_organizations_4_tier_hierarchy_and_locations(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        fac_rows = [_sample_facility_row()]

        org_recs, org_q = map_organizations(fac_rows, ref_index, config)
        loc_recs, loc_q = map_locations(fac_rows, ref_index, config)

        assert org_q == []
        assert loc_q == []
        # 1 MSHP + 1 DRS + 1 DPS + 1 FOSA = 4 Organization
        assert len(org_recs) == 4
        assert [r.hierarchy_depth for r in org_recs] == [0, 1, 2, 3]
        assert len(loc_recs) == 1
        assert loc_recs[0].resource["position"] == {"latitude": 6.136, "longitude": 1.212}

        audit = ref_index.audit_resources([r.resource for r in org_recs + loc_recs])
        assert audit.is_clean is True

    def test_patient_mpi_consolidation_preserves_all_source_identifiers(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        rows = [
            {
                **_base_trace(1, "patients.parquet"),
                "patient_id": "pat-dup-1",
                "mpi_id": "TG-MPI-CLUSTER-42",
                "identifier_value": "IPP-001",
                "nni": "TG-NNI-001",
                "family_name": "Koffi",
                "given_name": "Afi",
                "gender": "female",
                "birth_date": dt.date(1992, 7, 1),
                "age_precision": "approximate-year",
                "address_district_code": "TG-LOM-DS1",
                "address_region_code": "TG-LOM",
            },
            {
                **_base_trace(2, "patients.parquet"),
                "patient_id": "pat-dup-2",
                "mpi_id": "TG-MPI-CLUSTER-42",
                "identifier_value": "IPP-002",
                "nni": "TG-NNI-001",
                "family_name": "Koffi",
                "given_name": "Afi",
                "gender": "female",
                "birth_date": dt.date(1992, 7, 1),
                "age_precision": "approximate-year",
            },
        ]

        pat_recs, pat_q, genders = map_patients(rows, ref_index, config)
        assert pat_q == []
        assert len(pat_recs) == 1
        pat = pat_recs[0].resource
        construct_fhir_element("Patient", pat)

        # Les deux IPP et les deux patient_id sources sont préservés
        local_vals = {
            ident["value"] for ident in pat["identifier"] if ident["system"] == URI_PATIENT_LOCAL
        }
        mpi_vals = {
            ident["value"] for ident in pat["identifier"] if ident["system"] == URI_PATIENT_MPI
        }
        assert mpi_vals == {"TG-MPI-CLUSTER-42"}
        assert {"pat-dup-1", "pat-dup-2", "IPP-001", "IPP-002"}.issubset(local_vals)

        # Les deux patient_id et le mpi_id résolvent vers la même référence Patient
        ref1 = ref_index.resolve("Patient", "pat-dup-1")
        ref2 = ref_index.resolve("Patient", "pat-dup-2")
        ref_mpi = ref_index.resolve("Patient", "TG-MPI-CLUSTER-42")
        assert ref1 == ref2 == ref_mpi
        assert genders[ref1] == "female"

        # Extension VAL-003 YEAR_ONLY présente
        assert pat["extension"][0]["valueCodeableConcept"]["coding"][0]["code"] == "YEAR_ONLY"

    def test_patient_gender_conflict_in_mpi_cluster_goes_to_quarantine(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        rows = [
            {**_base_trace(1), "patient_id": "p1", "mpi_id": "MPI-BAD", "gender": "male"},
            {**_base_trace(2), "patient_id": "p2", "mpi_id": "MPI-BAD", "gender": "female"},
        ]
        pat_recs, pat_q, _ = map_patients(rows, ref_index, config)
        assert pat_recs == []
        assert len(pat_q) == 1
        assert pat_q[0].error_code == "FHIR_MAP_INV02_GENDER_CONFLICT"

    def test_observations_numeric_coded_composite_and_orphan_bp(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        ref_index.register("Patient", "mpi-1", deterministic_fhir_id("Patient", "mpi-1"))
        ref_index.register("Encounter", "enc-1", deterministic_fhir_id("Encounter", "enc-1"))
        ref_index.register("Encounter", "enc-2", deterministic_fhir_id("Encounter", "enc-2"))

        rows = [
            # 1. Numérique (Température)
            {
                **_base_trace(1),
                "observation_id": "obs-temp",
                "mpi_id": "mpi-1",
                "encounter_id": "enc-1",
                "category": "vital-signs",
                "loinc_code": "8310-5",
                "loinc_display": "Température corporelle",
                "value_numeric": 38.7,
                "unit": "Cel",
                "observation_datetime": dt.datetime(2025, 5, 1, 9, 0, tzinfo=dt.UTC),
            },
            # 2. Codée (TDR Paludisme Positif)
            {
                **_base_trace(2),
                "observation_id": "obs-tdr",
                "mpi_id": "mpi-1",
                "encounter_id": "enc-1",
                "category": "laboratory",
                "loinc_code": "58900-2",
                "loinc_display": "TDR Paludisme",
                "value_numeric": None,
                "unit": None,
                "value_string": "Positif",
                "observation_datetime": dt.datetime(2025, 5, 1, 9, 5, tzinfo=dt.UTC),
            },
            # 3. Composée Tension artérielle (PAS + PAD sur enc-1)
            {
                **_base_trace(3),
                "observation_id": "obs-pas",
                "mpi_id": "mpi-1",
                "encounter_id": "enc-1",
                "category": "vital-signs",
                "loinc_code": "8480-6",
                "loinc_display": "Pression artérielle systolique (PAS)",
                "value_numeric": 135.0,
                "unit": "mm[Hg]",
                "observation_datetime": dt.datetime(2025, 5, 1, 9, 10, tzinfo=dt.UTC),
            },
            {
                **_base_trace(4),
                "observation_id": "obs-pad",
                "mpi_id": "mpi-1",
                "encounter_id": "enc-1",
                "category": "vital-signs",
                "loinc_code": "8462-4",
                "loinc_display": "Pression artérielle diastolique (PAD)",
                "value_numeric": 85.0,
                "unit": "mm[Hg]",
                "observation_datetime": dt.datetime(2025, 5, 1, 9, 10, tzinfo=dt.UTC),
            },
            # 4. Cas limite : PAS isolée sans PAD sur enc-2 -> conservée en unitaire
            {
                **_base_trace(5),
                "observation_id": "obs-pas-orphan",
                "mpi_id": "mpi-1",
                "encounter_id": "enc-2",
                "category": "vital-signs",
                "loinc_code": "8480-6",
                "loinc_display": "Pression artérielle systolique (PAS)",
                "value_numeric": 120.0,
                "unit": "mm[Hg]",
                "observation_datetime": dt.datetime(2025, 5, 2, 10, 0, tzinfo=dt.UTC),
            },
        ]

        obs_recs, obs_q = map_observations(rows, ref_index, config)
        assert obs_q == []
        # 5 lignes -> 4 ressources (1 panel composé + 1 temp + 1 TDR codé + 1 PAS orpheline)
        assert len(obs_recs) == 4
        for rec in obs_recs:
            construct_fhir_element("Observation", rec.resource)

        by_loinc = {r.resource["code"]["coding"][0]["code"]: r.resource for r in obs_recs}
        assert "85354-9" in by_loinc
        bp_panel = by_loinc["85354-9"]
        assert len(bp_panel["component"]) == 2
        assert bp_panel["component"][0]["code"]["coding"][0]["code"] == "8480-6"
        assert bp_panel["component"][0]["valueQuantity"]["system"] == URI_UCUM
        assert bp_panel["component"][1]["code"]["coding"][0]["code"] == "8462-4"
        assert bp_panel["component"][1]["valueQuantity"]["value"] == 85.0

        assert by_loinc["8310-5"]["valueQuantity"]["code"] == "Cel"
        assert by_loinc["58900-2"]["valueCodeableConcept"]["coding"][0]["code"] == "POS"
        assert by_loinc["58900-2"]["valueCodeableConcept"]["text"] == "Positif"
        assert by_loinc["8480-6"]["valueQuantity"]["value"] == 120.0

    def test_condition_respects_pending_review_terminology_and_inv02(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        pat_ref = ref_index.register("Patient", "mpi-m", deterministic_fhir_id("Patient", "mpi-m"))
        ref_index.register("Encounter", "enc-1", deterministic_fhir_id("Encounter", "enc-1"))
        genders = {pat_ref: "male"}

        rows = [
            # Diagnostic en attente de revue humaine ("à revoir") -> jamais promu CIM-10
            {
                **_base_trace(1),
                "condition_id": "c-review",
                "mpi_id": "mpi-m",
                "encounter_id": "enc-1",
                "icd10_code": "B50.9",
                "icd10_display": "Paludisme a Plasmodium falciparumm",
                "clinical_status": "active",
            },
            # Violation INV-02 : diagnostic obstétrical sur patient masculin -> quarantaine
            {
                **_base_trace(2),
                "condition_id": "c-inv02",
                "mpi_id": "mpi-m",
                "encounter_id": "enc-1",
                "pathology_group": "SMI",
                "icd10_code": "O80",
                "icd10_display": "Accouchement spontané",
                "clinical_status": "active",
            },
        ]

        cond_recs, cond_q = map_conditions(
            rows,
            ref_index,
            config,
            patient_genders=genders,
            unapproved_terms={"paludisme a plasmodium falciparumm"},
        )
        assert len(cond_recs) == 1
        assert cond_recs[0].resource["code"]["coding"][0]["system"] == URI_CS_LOCAL_TERMS
        assert cond_recs[0].resource["code"]["coding"][0]["code"] == "A-REVOIR"
        assert len(cond_q) == 1
        assert cond_q[0].error_code == "FHIR_MAP_INV02_MATERNAL_MALE"

    def test_procedure_inv02_rejects_male_delivery_and_immunization_inv_dose(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        m_ref = ref_index.register("Patient", "mpi-m", deterministic_fhir_id("Patient", "mpi-m"))
        f_ref = ref_index.register("Patient", "mpi-f", deterministic_fhir_id("Patient", "mpi-f"))
        ref_index.register("Encounter", "e1", deterministic_fhir_id("Encounter", "e1"))

        preg_rows = [
            {
                **_base_trace(1),
                "pregnancy_id": "pr-bad",
                "mpi_id": "mpi-m",
                "encounter_id": "e1",
                "is_delivery": True,
                "snomed_code": "11466000",
                "icd10_code": "O82",
            },
            {
                **_base_trace(2),
                "pregnancy_id": "pr-ok",
                "mpi_id": "mpi-f",
                "encounter_id": "e1",
                "is_delivery": True,
                "snomed_code": "236973005",
                "icd10_code": "O80",
                "recorded_date": dt.date(2025, 2, 8),
            },
        ]
        proc_recs, proc_q = map_procedures(
            preg_rows, ref_index, config, patient_genders={m_ref: "male", f_ref: "female"}
        )
        assert len(proc_recs) == 1
        assert len(proc_q) == 1
        assert proc_q[0].error_code == "FHIR_MAP_INV02_OBSTETRIC_NON_FEMALE"

        imm_rows = [
            {
                **_base_trace(1),
                "immunization_id": "imm-bad",
                "mpi_id": "mpi-f",
                "encounter_id": "e1",
                "vaccine_code": "PENTA",
                "dose_number": 9,
                "occurrence_date": dt.date(2025, 3, 1),
            },
            {
                **_base_trace(2),
                "immunization_id": "imm-ok",
                "mpi_id": "mpi-f",
                "encounter_id": "e1",
                "vaccine_code": "PENTA",
                "dose_number": 2,
                "occurrence_date": dt.date(2025, 3, 1),
            },
        ]
        imm_recs, imm_q = map_immunizations(imm_rows, ref_index, config)
        assert len(imm_recs) == 1
        assert len(imm_q) == 1
        assert imm_q[0].error_code == "FHIR_MAP_INV_IMM_DOSE"

    def test_measure_report_aggregates_without_patient_data(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        ref_index.register(
            "Organization",
            "TG-CEN-BLI",
            deterministic_fhir_id("Organization", "DISTRICT:TG-CEN-BLI"),
        )
        agg_rows = [
            {
                **_base_trace(1, "dhis2.parquet"),
                "indicator_id": "IND_1",
                "district_code": "TG-CEN-BLI",
                "period": "202502",
                "data_element_id": "DE_ANC1",
                "data_element_name": "CPN 1",
                "value": 93,
            },
            {
                **_base_trace(2, "dhis2.parquet"),
                "indicator_id": "IND_2",
                "district_code": "TG-CEN-BLI",
                "period": "202502",
                "data_element_id": "DE_MALARIA",
                "data_element_name": "Paludisme confirmé",
                "value": 142,
            },
        ]
        mr_recs, mr_q = map_measure_reports(agg_rows, ref_index, config)
        assert mr_q == []
        assert len(mr_recs) == 1
        mr = mr_recs[0].resource
        construct_fhir_element("MeasureReport", mr)
        assert mr["type"] == "summary"
        assert mr["period"]["start"] == "2025-02-01T00:00:00Z"
        assert mr["period"]["end"] == "2025-02-28T23:59:59Z"
        assert len(mr["group"]) == 2
        assert "Patient/" not in json.dumps(mr)


class TestBundlerAndEndToEndPipeline:
    """Tests d'assemblage de Bundles, d'idempotence bit-à-bit et d'E2E sur data/canonical/."""

    def test_topological_sort_and_transaction_bundle_assembly(self) -> None:
        config = load_fhir_mapping_config(PROJECT_ROOT / "config" / "fhir_mapping_rules.yaml")
        ref_index = ReferenceIndex()
        fac_rows = [_sample_facility_row()]
        org_recs, _ = map_organizations(fac_rows, ref_index, config)
        loc_recs, _ = map_locations(fac_rows, ref_index, config)
        pat_recs, _, _ = map_patients(
            [
                {
                    **_base_trace(1),
                    "patient_id": "p1",
                    "mpi_id": "mpi-1",
                    "gender": "female",
                }
            ],
            ref_index,
            config,
        )
        enc_recs, _ = map_encounters(
            [
                {
                    **_base_trace(1),
                    "encounter_id": "e1",
                    "mpi_id": "mpi-1",
                    "facility_id": "fac-chu-01",
                    "encounter_class": "ambulatory",
                }
            ],
            ref_index,
            config,
        )
        med_recs, _ = map_medications(
            [
                {
                    **_base_trace(1),
                    "medication_request_id": "m1",
                    "mpi_id": "mpi-1",
                    "encounter_id": "e1",
                    "atc_code": "P01BF01",
                    "medication_name": "Artéméther + Luméfantrine",
                }
            ],
            ref_index,
            config,
        )

        # Entrée volontairement mélangée
        shuffled = med_recs + enc_recs + loc_recs + pat_recs + list(reversed(org_recs))
        ordered = sort_resources_topologically(shuffled, config.dependency_order)
        types_seq = [r.resource_type for r in ordered]
        assert types_seq == [
            "Organization",
            "Organization",
            "Organization",
            "Organization",
            "Location",
            "Patient",
            "Encounter",
            "MedicationRequest",
        ]

        bundles = assemble_transaction_bundles(ordered, bundle_size=3, request_method="PUT")
        assert len(bundles) == 3
        for b in bundles:
            parsed = Bundle.parse_obj(b)
            assert parsed.type == "transaction"
            for entry in b["entry"]:
                assert entry["request"]["method"] == "PUT"
                assert entry["request"]["url"] == (
                    f"{entry['resource']['resourceType']}/{entry['resource']['id']}"
                )

    def test_e2e_canonical_pipeline_zero_broken_refs_and_bit_for_bit_idempotence(
        self, tmp_path: Path
    ) -> None:
        """Exécute le pipeline complet deux fois sur data/canonical/ et vérifie l'idempotence SHA-256."""
        canonical_dir = PROJECT_ROOT / "data" / "canonical"
        if not canonical_dir.exists() or not (canonical_dir / "patients.parquet").exists():
            pytest.skip("data/canonical/ non généré localement")

        out1 = tmp_path / "run1"
        out2 = tmp_path / "run2"
        q1 = tmp_path / "q1"
        q2 = tmp_path / "q2"

        summary1 = run_fhir_transform_pipeline(
            canonical_dir=canonical_dir,
            output_dir=out1,
            quarantine_dir=q1,
            bundle_size=100,
            validate_ig=True,
        )
        summary2 = run_fhir_transform_pipeline(
            canonical_dir=canonical_dir,
            output_dir=out2,
            quarantine_dir=q2,
            bundle_size=100,
            validate_ig=True,
        )

        # Invariants Étape 12
        assert summary1.reference_audit.is_clean is True
        assert summary1.reference_audit.total_references > 10000
        assert summary1.quarantine_count == 0
        assert summary1.counts_by_resource_type["Patient"] == 1000
        assert summary1.counts_by_resource_type["Organization"] == 236
        assert summary1.counts_by_resource_type["Location"] == 185
        assert summary1.counts_by_resource_type["Encounter"] == 1302
        assert summary1.counts_by_resource_type["Condition"] == 1302
        assert summary1.counts_by_resource_type["Observation"] == 1658
        assert summary1.counts_by_resource_type["Procedure"] == 12
        assert summary1.counts_by_resource_type["MedicationRequest"] == 1302
        assert summary1.counts_by_resource_type["Immunization"] == 305
        assert summary1.counts_by_resource_type["MeasureReport"] == 528

        # Idempotence bit-à-bit prouvée par empreinte SHA-256 du manifeste et de chaque Bundle
        assert summary1.manifest_sha256 == summary2.manifest_sha256
        manifest1 = json.loads((out1 / "generation_manifest.json").read_text(encoding="utf-8"))
        manifest2 = json.loads((out2 / "generation_manifest.json").read_text(encoding="utf-8"))
        assert manifest1 == manifest2

        # Vérification des 100 observations composées tension artérielle (85354-9) et des 5280 valeurs DHIS2
        bp_count = 0
        for bfile in sorted((out1 / "bundles").glob("*.json")):
            bundle_data = json.loads(bfile.read_text(encoding="utf-8"))
            Bundle.parse_obj(bundle_data)
            for entry in bundle_data["entry"]:
                res = entry["resource"]
                if res["resourceType"] == "Observation":
                    code = res["code"]["coding"][0]["code"]
                    if code == "85354-9":
                        bp_count += 1
                        assert len(res["component"]) == 2
                        assert res["code"]["coding"][0]["system"] == URI_LOINC
        assert bp_count == 100

        mr_group_total = 0
        for bfile in sorted((out1 / "measure_reports").glob("*.json")):
            bundle_data = json.loads(bfile.read_text(encoding="utf-8"))
            Bundle.parse_obj(bundle_data)
            for entry in bundle_data["entry"]:
                res = entry["resource"]
                assert res["resourceType"] == "MeasureReport"
                mr_group_total += len(res["group"])
        assert mr_group_total == 5280

        # Vérification de l'index Parquet de traçabilité
        idx_table = pq.read_table(out1 / "fhir_resource_index.parquet")
        assert idx_table.num_rows == (
            summary1.total_clinical_resources + summary1.total_measure_reports
        )

    def test_non_blocking_quarantine_isolates_corrupted_record(self, tmp_path: Path) -> None:
        """Un enregistrement invalide dans un lot va en quarantaine sans bloquer le reste."""
        mini_canonical = tmp_path / "mini_canonical"
        mini_canonical.mkdir()

        pq.write_table(
            pa.Table.from_pylist([_sample_facility_row()]),
            mini_canonical / "facility.parquet",
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        **_base_trace(1),
                        "patient_id": "p-ok",
                        "mpi_id": "mpi-ok",
                        "gender": "female",
                    },
                    {
                        **_base_trace(2),
                        "patient_id": "p-bad",
                        "mpi_id": "mpi-bad",
                        "gender": "INVALID_SEX",
                    },
                ]
            ),
            mini_canonical / "patients.parquet",
        )

        pipeline = FhirTransformPipeline()
        summary = pipeline.run(
            canonical_dir=mini_canonical,
            output_dir=tmp_path / "out",
            quarantine_dir=tmp_path / "quarantine",
            bundle_size=10,
            validate_ig=True,
        )
        assert summary.counts_by_resource_type["Patient"] == 1
        assert summary.quarantine_count == 1
        assert summary.reference_audit.is_clean is True
        q_table = pq.read_table(tmp_path / "quarantine" / "fhir_transform_quarantine.parquet")
        assert q_table.num_rows == 1
        assert q_table["error_code"].to_pylist() == ["FHIR_MAP_PAT_INVALID_GENDER"]
