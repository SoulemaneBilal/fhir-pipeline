"""Générateur d'exports analytiques Parquet/CSV pour l'IA (Étape 17).

Extrait les tables OMOP CDM 5.4 depuis DuckDB, applique la pseudonymisation salée
HMAC-SHA256 et la généralisation des quasi-identifiants, sépare strictement
variables explicatives (features) et cibles (targets), valide 100 % des tables
avec Pandera (`strict=True`), vérifie l'absence absolue d'identifiants directs
et exporte en Apache Parquet (SNAPPY) + miroir CSV déterministe.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from src.export_ai.contracts import ALL_AI_PANDERA_SCHEMAS
from src.export_ai.pseudonymizer import (
    DEFAULT_AI_EXPORT_CONFIG_PATH,
    audit_no_direct_identifiers,
    classify_condition_group,
    generalize_age_group,
    generalize_facility_level,
    generalize_quarter,
    generalize_region_code,
    generalize_year_month,
    hmac_pseudonymize,
    load_ai_export_config,
    resolve_pseudonymization_salt,
)
from src.export_ai.schemas import (
    AiExportConfig,
    AiExportSummary,
    ExportedTableArtifact,
)

DEFAULT_OMOP_DUCKDB_PATH: Path = Path("data/gold/omop/omop_cdm.duckdb")
DEFAULT_AI_OUTPUT_DIR: Path = Path("data/gold/ai")
MANIFEST_FILENAME: str = "export_manifest.json"

_PEV_VACCINE_CODES: frozenset[str] = frozenset(
    {"BCG", "VPO", "PENTA", "RR", "VAA", "PCV13", "ROTA"}
)
_INFECTIOUS_GROUPS: frozenset[str] = frozenset({"Malaria", "IRA", "Diarrhea", "TB", "HIV"})
_CHRONIC_NCD_GROUPS: frozenset[str] = frozenset({"HTA", "Diabetes"})

_OMOP_PSEUDO_TABLE_NAMES: tuple[str, ...] = (
    "person_pseudo",
    "visit_occurrence_pseudo",
    "condition_occurrence_pseudo",
    "measurement_pseudo",
    "drug_exposure_pseudo",
    "procedure_occurrence_pseudo",
)
_ML_TABLE_NAMES: tuple[str, ...] = (
    "visit_features",
    "visit_targets",
    "patient_features",
    "patient_targets",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def _safe_max(values: list[float]) -> float | None:
    if not values:
        return None
    return round(max(values), 4)


def _build_all_ai_dataframes(
    con: duckdb.DuckDBPyConnection,
    config: AiExportConfig,
    salt: str,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Construit les 6 tables OMOP pseudonymisées et les 4 tables ML features/targets."""
    cdm = config.cdm_schema
    hex_len = config.pseudonymization.digest_hex_length

    # 1. Référentiels structures (uniquement pour généralisation niveau/région + audit)
    loc_rows = con.execute(f"SELECT location_id, state FROM {cdm}.location").fetchall()
    region_by_loc: dict[int, str] = {
        int(r[0]): generalize_region_code(r[1], config.allowed_regions) for r in loc_rows
    }

    cs_rows = con.execute(
        f"""
        SELECT care_site_id, care_site_name, place_of_service_source_value, location_id
        FROM {cdm}.care_site
        """
    ).fetchall()
    facility_level_by_cs: dict[int, str] = {}
    region_by_cs: dict[int, str] = {}
    known_facility_names: list[str] = []
    for cs_id, cs_name, pos_src, loc_id in cs_rows:
        cid = int(cs_id)
        if cs_name:
            known_facility_names.append(str(cs_name))
        facility_level_by_cs[cid] = generalize_facility_level(
            pos_src, config.allowed_facility_levels
        )
        region_by_cs[cid] = (
            region_by_loc.get(int(loc_id), "UNKNOWN") if loc_id is not None else "UNKNOWN"
        )

    # 2. PERSON -> person_pseudo
    person_rows = con.execute(
        f"""
        SELECT person_id, gender_concept_id, year_of_birth, location_id, care_site_id
        FROM {cdm}.person
        ORDER BY person_id
        """
    ).fetchall()
    patient_pseudo_by_id: dict[int, str] = {}
    patient_meta: dict[int, dict[str, Any]] = {}
    person_pseudo_records: list[dict[str, Any]] = []

    for pid_raw, g_cid, yob, loc_id, cs_id in person_rows:
        pid = int(pid_raw)
        pseudo_pid = hmac_pseudonymize("person", pid, salt, hex_length=hex_len)
        patient_pseudo_by_id[pid] = pseudo_pid
        gender_cid = int(g_cid)
        gender_code = "M" if gender_cid == 8507 else "F"
        age_group = generalize_age_group(int(yob) if yob is not None else None, config)
        region = (
            region_by_loc.get(int(loc_id), "UNKNOWN")
            if loc_id is not None
            else (region_by_cs.get(int(cs_id), "UNKNOWN") if cs_id is not None else "UNKNOWN")
        )
        fac_level = (
            facility_level_by_cs.get(int(cs_id), "UNKNOWN") if cs_id is not None else "UNKNOWN"
        )
        patient_meta[pid] = {
            "patient_pseudo_id": pseudo_pid,
            "gender_concept_id": gender_cid,
            "gender_code": gender_code,
            "age_group": age_group,
            "health_region_code": region,
            "primary_facility_level": fac_level,
        }
        person_pseudo_records.append(dict(patient_meta[pid]))

    # 3. VISIT_OCCURRENCE -> visit_occurrence_pseudo + ordre chronologique par patient
    visit_rows = con.execute(
        f"""
        SELECT visit_occurrence_id, person_id, visit_concept_id,
               visit_start_date, visit_end_date, care_site_id
        FROM {cdm}.visit_occurrence
        ORDER BY person_id, visit_start_date, visit_occurrence_id
        """
    ).fetchall()
    visit_pseudo_by_id: dict[int, str] = {}
    visit_meta: dict[int, dict[str, Any]] = {}
    visit_pseudo_records: list[dict[str, Any]] = []
    prior_visits_counter: Counter[int] = Counter()
    patient_visit_stats: dict[int, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "inpatient": 0, "outpatient": 0}
    )

    for vid_raw, pid_raw, v_cid, v_start, v_end, cs_id in visit_rows:
        vid = int(vid_raw)
        pid = int(pid_raw)
        pseudo_vid = hmac_pseudonymize("visit", vid, salt, hex_length=hex_len)
        pseudo_pid = patient_pseudo_by_id[pid]
        visit_pseudo_by_id[vid] = pseudo_vid
        visit_cid = int(v_cid)

        los = 0
        if isinstance(v_start, dt.date) and isinstance(v_end, dt.date):
            los = max(0, (v_end - v_start).days)

        ym = generalize_year_month(v_start)
        qtr = generalize_quarter(v_start)
        fac_lvl = (
            facility_level_by_cs.get(int(cs_id), patient_meta[pid]["primary_facility_level"])
            if cs_id is not None
            else patient_meta[pid]["primary_facility_level"]
        )
        region = (
            region_by_cs.get(int(cs_id), patient_meta[pid]["health_region_code"])
            if cs_id is not None
            else patient_meta[pid]["health_region_code"]
        )

        prior_cnt = prior_visits_counter[pid]
        prior_visits_counter[pid] += 1

        patient_visit_stats[pid]["total"] += 1
        if visit_cid == 9201:
            patient_visit_stats[pid]["inpatient"] += 1
        else:
            patient_visit_stats[pid]["outpatient"] += 1

        visit_meta[vid] = {
            "visit_pseudo_id": pseudo_vid,
            "patient_pseudo_id": pseudo_pid,
            "person_id_internal": pid,
            "visit_concept_id": visit_cid,
            "event_year_month": ym,
            "event_quarter": qtr,
            "length_of_stay_days": los,
            "facility_level": fac_lvl,
            "health_region_code": region,
            "prior_visit_count": prior_cnt,
        }
        visit_pseudo_records.append(
            {
                "visit_pseudo_id": pseudo_vid,
                "patient_pseudo_id": pseudo_pid,
                "visit_concept_id": visit_cid,
                "event_year_month": ym,
                "event_quarter": qtr,
                "length_of_stay_days": los,
                "facility_level": fac_lvl,
                "health_region_code": region,
            }
        )

    # 4. CONDITION_OCCURRENCE -> condition_occurrence_pseudo + cibles pathologiques
    cond_rows = con.execute(
        f"""
        SELECT condition_occurrence_id, person_id, visit_occurrence_id,
               condition_concept_id, condition_source_value, condition_start_date
        FROM {cdm}.condition_occurrence
        ORDER BY condition_occurrence_id
        """
    ).fetchall()
    condition_pseudo_records: list[dict[str, Any]] = []
    visit_condition_groups: dict[int, list[str]] = defaultdict(list)
    patient_condition_groups: dict[int, set[str]] = defaultdict(set)

    for cid_raw, pid_raw, vid_raw, concept_id, src_val, start_d in cond_rows:
        pid = int(pid_raw)
        vid = int(vid_raw) if vid_raw is not None else None
        group = classify_condition_group(src_val, config.condition_group_prefixes)
        if vid is not None:
            visit_condition_groups[vid].append(group)
        patient_condition_groups[pid].add(group)
        condition_pseudo_records.append(
            {
                "condition_pseudo_id": hmac_pseudonymize(
                    "condition", int(cid_raw), salt, hex_length=hex_len
                ),
                "patient_pseudo_id": patient_pseudo_by_id[pid],
                "visit_pseudo_id": visit_pseudo_by_id.get(vid) if vid is not None else None,
                "condition_concept_id": int(concept_id),
                "condition_group": group,
                "event_year_month": generalize_year_month(start_d),
                "event_quarter": generalize_quarter(start_d),
            }
        )

    # 5. MEASUREMENT -> measurement_pseudo + agrégats séjour/patient
    meas_rows = con.execute(
        f"""
        SELECT measurement_id, person_id, visit_occurrence_id, measurement_concept_id,
               measurement_source_value, value_as_number, value_as_concept_id,
               unit_source_value, measurement_date
        FROM {cdm}.measurement
        ORDER BY measurement_id
        """
    ).fetchall()
    measurement_pseudo_records: list[dict[str, Any]] = []
    visit_num_meas: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    visit_qual_meas: dict[int, dict[str, int]] = defaultdict(
        lambda: {"rdt_malaria": 0, "hiv": 0, "genexpert": 0}
    )
    patient_num_meas: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    patient_qual_meas: dict[int, dict[str, int]] = defaultdict(
        lambda: {"rdt_malaria": 0, "hiv": 0, "genexpert": 0}
    )
    patient_meas_count: Counter[int] = Counter()

    for (
        mid_raw,
        pid_raw,
        vid_raw,
        concept_id,
        loinc_src,
        val_num,
        val_cid,
        unit_src,
        m_date,
    ) in meas_rows:
        pid = int(pid_raw)
        vid = int(vid_raw) if vid_raw is not None else None
        loinc = str(loinc_src or "").strip()
        num_f = float(val_num) if val_num is not None else None
        val_c_f = float(val_cid) if val_cid is not None else None

        patient_meas_count[pid] += 1
        if num_f is not None:
            patient_num_meas[pid][loinc].append(num_f)
            if vid is not None:
                visit_num_meas[vid][loinc].append(num_f)

        # Résultats qualitatifs positifs / détectés (9191 Positive, 4126681 Detected, 4181412 Present)
        is_positive = val_cid is not None and int(val_cid) in {9191, 4126681, 4181412}
        if is_positive:
            if loinc == "58900-2":
                patient_qual_meas[pid]["rdt_malaria"] = 1
                if vid is not None:
                    visit_qual_meas[vid]["rdt_malaria"] = 1
            elif loinc == "75622-1":
                patient_qual_meas[pid]["hiv"] = 1
                if vid is not None:
                    visit_qual_meas[vid]["hiv"] = 1
            elif loinc == "89371-9":
                patient_qual_meas[pid]["genexpert"] = 1
                if vid is not None:
                    visit_qual_meas[vid]["genexpert"] = 1

        measurement_pseudo_records.append(
            {
                "measurement_pseudo_id": hmac_pseudonymize(
                    "measurement", int(mid_raw), salt, hex_length=hex_len
                ),
                "patient_pseudo_id": patient_pseudo_by_id[pid],
                "visit_pseudo_id": visit_pseudo_by_id.get(vid) if vid is not None else None,
                "measurement_concept_id": int(concept_id),
                "measurement_loinc_code": loinc,
                "value_as_number": num_f,
                "value_as_concept_id": val_c_f,
                "unit_source_value": str(unit_src) if unit_src is not None else None,
                "event_year_month": generalize_year_month(m_date),
            }
        )

    # 6. DRUG_EXPOSURE -> drug_exposure_pseudo + compteurs médicaments vs vaccins
    drug_rows = con.execute(
        f"""
        SELECT drug_exposure_id, person_id, visit_occurrence_id, drug_concept_id,
               drug_type_concept_id, drug_source_value, sig, drug_exposure_start_date
        FROM {cdm}.drug_exposure
        ORDER BY drug_exposure_id
        """
    ).fetchall()
    drug_pseudo_records: list[dict[str, Any]] = []
    visit_drug_count: Counter[int] = Counter()
    visit_vaccine_count: Counter[int] = Counter()
    patient_drug_count: Counter[int] = Counter()
    patient_vaccine_count: Counter[int] = Counter()

    for did_raw, pid_raw, vid_raw, concept_id, type_cid, src_val, sig_val, start_d in drug_rows:
        pid = int(pid_raw)
        vid = int(vid_raw) if vid_raw is not None else None
        src_upper = str(src_val or "").strip().upper()
        sig_upper = str(sig_val or "").strip().upper()
        is_vac = (
            1 if (src_upper in _PEV_VACCINE_CODES or sig_upper.startswith("VACCINATION PEV")) else 0
        )

        if is_vac:
            patient_vaccine_count[pid] += 1
            if vid is not None:
                visit_vaccine_count[vid] += 1
        else:
            patient_drug_count[pid] += 1
            if vid is not None:
                visit_drug_count[vid] += 1

        drug_pseudo_records.append(
            {
                "drug_pseudo_id": hmac_pseudonymize("drug", int(did_raw), salt, hex_length=hex_len),
                "patient_pseudo_id": patient_pseudo_by_id[pid],
                "visit_pseudo_id": visit_pseudo_by_id.get(vid) if vid is not None else None,
                "drug_concept_id": int(concept_id),
                "drug_type_concept_id": int(type_cid),
                "is_vaccine": is_vac,
                "event_year_month": generalize_year_month(start_d),
            }
        )

    # 7. PROCEDURE_OCCURRENCE -> procedure_occurrence_pseudo
    proc_rows = con.execute(
        f"""
        SELECT procedure_occurrence_id, person_id, visit_occurrence_id,
               procedure_concept_id, procedure_date
        FROM {cdm}.procedure_occurrence
        ORDER BY procedure_occurrence_id
        """
    ).fetchall()
    procedure_pseudo_records: list[dict[str, Any]] = []
    visit_proc_count: Counter[int] = Counter()
    patient_proc_count: Counter[int] = Counter()

    for prid_raw, pid_raw, vid_raw, concept_id, p_date in proc_rows:
        pid = int(pid_raw)
        vid = int(vid_raw) if vid_raw is not None else None
        patient_proc_count[pid] += 1
        if vid is not None:
            visit_proc_count[vid] += 1
        procedure_pseudo_records.append(
            {
                "procedure_pseudo_id": hmac_pseudonymize(
                    "procedure", int(prid_raw), salt, hex_length=hex_len
                ),
                "patient_pseudo_id": patient_pseudo_by_id[pid],
                "visit_pseudo_id": visit_pseudo_by_id.get(vid) if vid is not None else None,
                "procedure_concept_id": int(concept_id),
                "event_year_month": generalize_year_month(p_date),
            }
        )

    # 8. Tables dénormalisées par séjour : visit_features + visit_targets (séparation stricte)
    visit_features_records: list[dict[str, Any]] = []
    visit_targets_records: list[dict[str, Any]] = []

    for vid, vmeta in visit_meta.items():
        pid = vmeta["person_id_internal"]
        pmeta = patient_meta[pid]
        v_nums = visit_num_meas[vid]
        v_qual = visit_qual_meas[vid]

        temp_mean = _safe_mean(v_nums.get("8310-5", []))
        sbp_mean = _safe_mean(v_nums.get("8480-6", []))
        dbp_mean = _safe_mean(v_nums.get("8462-4", []))
        rr_mean = _safe_mean(v_nums.get("9279-1", []))
        glu_mean = _safe_mean(v_nums.get("1558-6", []))
        ga_mean = _safe_mean(v_nums.get("11884-4", []))
        muac_mean = _safe_mean(v_nums.get("56072-2", []))

        has_fever = 1 if (temp_mean is not None and temp_mean >= 38.5) else 0
        has_hta_bp = (
            1
            if (
                (sbp_mean is not None and sbp_mean >= 140.0)
                or (dbp_mean is not None and dbp_mean >= 90.0)
            )
            else 0
        )

        visit_features_records.append(
            {
                "visit_pseudo_id": vmeta["visit_pseudo_id"],
                "patient_pseudo_id": vmeta["patient_pseudo_id"],
                "gender_code": pmeta["gender_code"],
                "age_group": pmeta["age_group"],
                "health_region_code": vmeta["health_region_code"],
                "facility_level": vmeta["facility_level"],
                "event_year_month": vmeta["event_year_month"],
                "event_quarter": vmeta["event_quarter"],
                "length_of_stay_days": vmeta["length_of_stay_days"],
                "temp_cel_mean": temp_mean,
                "sbp_mmhg_mean": sbp_mean,
                "dbp_mmhg_mean": dbp_mean,
                "resp_rate_mean": rr_mean,
                "fasting_glucose_gl_mean": glu_mean,
                "gestational_age_wk_mean": ga_mean,
                "muac_mm_mean": muac_mean,
                "rdt_malaria_positive": v_qual["rdt_malaria"],
                "hiv_test_positive": v_qual["hiv"],
                "genexpert_detected": v_qual["genexpert"],
                "drug_count": int(visit_drug_count[vid]),
                "vaccine_count": int(visit_vaccine_count[vid]),
                "procedure_count": int(visit_proc_count[vid]),
                "has_fever_ge_38_5": has_fever,
                "has_hypertension_bp": has_hta_bp,
                "prior_visit_count": int(vmeta["prior_visit_count"]),
            }
        )

        cgroups = visit_condition_groups.get(vid, [])
        primary_group = cgroups[0] if cgroups else "Other"
        visit_targets_records.append(
            {
                "visit_pseudo_id": vmeta["visit_pseudo_id"],
                "target_hospitalized": 1 if vmeta["visit_concept_id"] == 9201 else 0,
                "target_malaria": 1 if "Malaria" in cgroups else 0,
                "target_ira": 1 if "IRA" in cgroups else 0,
                "target_primary_condition_group": primary_group,
            }
        )

    # 9. Tables dénormalisées par patient : patient_features + patient_targets
    patient_features_records: list[dict[str, Any]] = []
    patient_targets_records: list[dict[str, Any]] = []

    for pid, pmeta in patient_meta.items():
        vstats = patient_visit_stats[pid]
        p_nums = patient_num_meas[pid]
        p_qual = patient_qual_meas[pid]
        p_groups = patient_condition_groups[pid]

        patient_features_records.append(
            {
                "patient_pseudo_id": pmeta["patient_pseudo_id"],
                "gender_code": pmeta["gender_code"],
                "age_group": pmeta["age_group"],
                "health_region_code": pmeta["health_region_code"],
                "primary_facility_level": pmeta["primary_facility_level"],
                "total_visits": int(vstats["total"]),
                "inpatient_visits": int(vstats["inpatient"]),
                "outpatient_visits": int(vstats["outpatient"]),
                "total_measurements": int(patient_meas_count[pid]),
                "total_drugs": int(patient_drug_count[pid]),
                "total_vaccines": int(patient_vaccine_count[pid]),
                "total_procedures": int(patient_proc_count[pid]),
                "mean_temp_cel": _safe_mean(p_nums.get("8310-5", [])),
                "max_temp_cel": _safe_max(p_nums.get("8310-5", [])),
                "mean_sbp_mmhg": _safe_mean(p_nums.get("8480-6", [])),
                "mean_dbp_mmhg": _safe_mean(p_nums.get("8462-4", [])),
                "mean_resp_rate": _safe_mean(p_nums.get("9279-1", [])),
                "mean_fasting_glucose_gl": _safe_mean(p_nums.get("1558-6", [])),
                "ever_rdt_malaria_positive": int(p_qual["rdt_malaria"]),
                "ever_hiv_positive": int(p_qual["hiv"]),
                "ever_genexpert_detected": int(p_qual["genexpert"]),
            }
        )

        patient_targets_records.append(
            {
                "patient_pseudo_id": pmeta["patient_pseudo_id"],
                "target_any_hospitalization": 1 if vstats["inpatient"] > 0 else 0,
                "target_chronic_ncd": 1 if bool(p_groups & _CHRONIC_NCD_GROUPS) else 0,
                "target_infectious_burden": 1 if bool(p_groups & _INFECTIOUS_GROUPS) else 0,
                "target_poly_visit": 1 if vstats["total"] >= 2 else 0,
            }
        )

    # 10. Construction des DataFrames triés de façon déterministe
    def _to_df(records: list[dict[str, Any]], sort_col: str, columns: list[str]) -> pd.DataFrame:
        if not records:
            return pd.DataFrame(columns=columns)
        df = pd.DataFrame(records)[columns]
        return df.sort_values(by=sort_col, kind="mergesort").reset_index(drop=True)

    tables: dict[str, pd.DataFrame] = {
        "person_pseudo": _to_df(
            person_pseudo_records,
            "patient_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["person_pseudo"].columns.keys()),
        ),
        "visit_occurrence_pseudo": _to_df(
            visit_pseudo_records,
            "visit_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["visit_occurrence_pseudo"].columns.keys()),
        ),
        "condition_occurrence_pseudo": _to_df(
            condition_pseudo_records,
            "condition_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["condition_occurrence_pseudo"].columns.keys()),
        ),
        "measurement_pseudo": _to_df(
            measurement_pseudo_records,
            "measurement_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["measurement_pseudo"].columns.keys()),
        ),
        "drug_exposure_pseudo": _to_df(
            drug_pseudo_records,
            "drug_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["drug_exposure_pseudo"].columns.keys()),
        ),
        "procedure_occurrence_pseudo": _to_df(
            procedure_pseudo_records,
            "procedure_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["procedure_occurrence_pseudo"].columns.keys()),
        ),
        "visit_features": _to_df(
            visit_features_records,
            "visit_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["visit_features"].columns.keys()),
        ),
        "visit_targets": _to_df(
            visit_targets_records,
            "visit_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["visit_targets"].columns.keys()),
        ),
        "patient_features": _to_df(
            patient_features_records,
            "patient_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["patient_features"].columns.keys()),
        ),
        "patient_targets": _to_df(
            patient_targets_records,
            "patient_pseudo_id",
            list(ALL_AI_PANDERA_SCHEMAS["patient_targets"].columns.keys()),
        ),
    }

    # Forçage des types float64 pour les colonnes numériques nullable (évite object sur colonnes vides)
    for tbl_name, df in tables.items():
        schema = ALL_AI_PANDERA_SCHEMAS[tbl_name]
        for col_name, col_spec in schema.columns.items():
            if col_name not in df.columns:
                continue
            dtype_str = str(col_spec.dtype)
            if "float" in dtype_str:
                df[col_name] = pd.to_numeric(df[col_name], errors="coerce").astype("float64")
            elif "int" in dtype_str and not df.empty:
                df[col_name] = df[col_name].astype("int64")

    return tables, known_facility_names


def generate_ai_exports(
    duckdb_path: Path = DEFAULT_OMOP_DUCKDB_PATH,
    output_dir: Path = DEFAULT_AI_OUTPUT_DIR,
    config_path: Path = DEFAULT_AI_EXPORT_CONFIG_PATH,
    export_format: str = "parquet",
    with_csv_mirror: bool = True,
    explicit_salt: str | None = None,
    dry_run: bool = False,
) -> AiExportSummary:
    """Exécute la génération, la validation Pandera et l'audit confidentialité des exports IA."""
    fmt = export_format.strip().lower()
    if fmt not in {"parquet", "csv", "both"}:
        raise ValueError(
            f"Format d'export IA non supporté : {export_format!r} (parquet, csv, both)"
        )

    cfg = load_ai_export_config(config_path)
    salt, salt_source = resolve_pseudonymization_salt(cfg, explicit_salt=explicit_salt)

    db_path = Path(duckdb_path)
    if not db_path.exists():
        raise FileNotFoundError(
            f"Base DuckDB OMOP introuvable : {db_path}. Exécutez d'abord `pipeline omop transform`."
        )

    out_dir = Path(output_dir)
    generated_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        tables, known_facility_names = _build_all_ai_dataframes(con, cfg, salt)
    finally:
        con.close()

    # 1. Validation stricte Pandera sur 100 % des 10 tables
    validated_tables: dict[str, pd.DataFrame] = {}
    for tbl_name, df in tables.items():
        schema = ALL_AI_PANDERA_SCHEMAS[tbl_name]
        validated_tables[tbl_name] = schema.validate(df, lazy=True)

    # 2. Audit anti-fuite d'identifiants directs (bloquant avant écriture disque)
    privacy_audit = audit_no_direct_identifiers(
        validated_tables,
        cfg,
        known_facility_names=known_facility_names,
        raise_on_violation=True,
    )

    if dry_run:
        artifacts = [
            ExportedTableArtifact(
                table_name=tbl_name,
                category="omop_table"
                if tbl_name in _OMOP_PSEUDO_TABLE_NAMES
                else "ml_denormalized",
                row_count=len(df),
                column_count=len(df.columns),
                pandera_validated=True,
            )
            for tbl_name, df in validated_tables.items()
        ]
        return AiExportSummary(
            generated_at=generated_at,
            duckdb_path=db_path,
            output_dir=out_dir,
            export_format=fmt,
            with_csv_mirror=with_csv_mirror,
            salt_source=salt_source,
            artifacts=artifacts,
            privacy_audit=privacy_audit,
            dry_run=True,
        )

    # 3. Persistance Parquet (prioritaire) et miroir CSV
    omop_out_dir = out_dir / "omop_tables"
    omop_out_dir.mkdir(parents=True, exist_ok=True)

    write_parquet = fmt in {"parquet", "both"}
    artifacts_out: list[ExportedTableArtifact] = []

    for tbl_name, df in validated_tables.items():
        is_omop = tbl_name in _OMOP_PSEUDO_TABLE_NAMES
        category = "omop_table" if is_omop else "ml_denormalized"
        target_dir = omop_out_dir if is_omop else out_dir

        pq_path: Path | None = None
        pq_sha: str | None = None
        csv_path: Path | None = None
        csv_sha: str | None = None

        if write_parquet or is_omop:
            pq_path = target_dir / f"{tbl_name}.parquet"
            df.to_parquet(pq_path, index=False, compression="snappy", engine="pyarrow")
            pq_sha = _sha256_file(pq_path)

        should_write_csv = (not is_omop and (with_csv_mirror or fmt in {"csv", "both"})) or (
            is_omop and fmt == "csv"
        )
        if should_write_csv:
            csv_path = target_dir / f"{tbl_name}.csv"
            df.to_csv(csv_path, index=False, encoding="utf-8", lineterminator="\n")
            csv_sha = _sha256_file(csv_path)

        artifacts_out.append(
            ExportedTableArtifact(
                table_name=tbl_name,
                category=category,
                row_count=len(df),
                column_count=len(df.columns),
                pandera_validated=True,
                parquet_path=pq_path,
                csv_path=csv_path,
                parquet_sha256=pq_sha,
                csv_sha256=csv_sha,
            )
        )

    # 4. Manifeste d'audit (le sel brut n'est JAMAIS écrit)
    manifest_payload: dict[str, Any] = {
        "generated_at": generated_at,
        "config_version": cfg.version,
        "export_format": fmt,
        "with_csv_mirror": with_csv_mirror,
        "pseudonymization": {
            "algorithm": cfg.pseudonymization.algorithm,
            "digest_hex_length": cfg.pseudonymization.digest_hex_length,
            "salt_source": salt_source,
            "val_005_status": "En attente validation DPO avant usage réel",
        },
        "privacy_audit": {
            "passed": privacy_audit.passed,
            "tables_scanned": privacy_audit.tables_scanned,
            "columns_scanned": privacy_audit.columns_scanned,
            "forbidden_column_hits": privacy_audit.forbidden_column_hits,
            "forbidden_value_hits": privacy_audit.forbidden_value_hits,
            "facility_name_hits": privacy_audit.facility_name_hits,
            "min_k_anonymity_qi": privacy_audit.min_k_anonymity_qi,
            "median_k_anonymity_qi": privacy_audit.median_k_anonymity_qi,
            "quasi_identifier_columns": list(privacy_audit.quasi_identifier_columns),
        },
        "tables": [
            {
                "table_name": a.table_name,
                "category": a.category,
                "row_count": a.row_count,
                "column_count": a.column_count,
                "pandera_validated": a.pandera_validated,
                "parquet_file": str(a.parquet_path.relative_to(out_dir))
                if a.parquet_path
                else None,
                "csv_file": str(a.csv_path.relative_to(out_dir)) if a.csv_path else None,
                "parquet_sha256": a.parquet_sha256,
                "csv_sha256": a.csv_sha256,
            }
            for a in artifacts_out
        ],
    }

    manifest_path = out_dir / MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    return AiExportSummary(
        generated_at=generated_at,
        duckdb_path=db_path,
        output_dir=out_dir,
        export_format=fmt,
        with_csv_mirror=with_csv_mirror,
        salt_source=salt_source,
        artifacts=artifacts_out,
        privacy_audit=privacy_audit,
        manifest_path=manifest_path,
        dry_run=False,
    )
