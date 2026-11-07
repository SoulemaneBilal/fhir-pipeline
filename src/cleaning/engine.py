"""Moteur central de nettoyage et normalisation Silver (Étape 7).

Conforme aux spécifications formelles de DISPATCH.md, PROJECT.md et AGENT.md :
- Orchestration déclarative multi-règles (dates VAL-003, noms togolais, UCUM VAL-007, sentinelles)
- Préservation stricte du lineage technique Bronze (source_file, source_row, ingested_at, content_hash)
- Isolation non bloquante des lignes corrompues vers data/quarantine/ (Principe #6)
- Traçabilité exhaustive de 100% des modifications de cellules (CleaningAuditLogger)
- Idempotence et déterminisme bit-à-bit (Principe #3)
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import pandas as pd

from src.cleaning.audit import CleaningAuditLogger, _is_none_or_nan, _values_are_equal
from src.cleaning.catalog import CleaningRulesCatalog, load_catalog
from src.cleaning.quarantine import (
    ERR_DATE_MALFORMED,
    ERR_MISSING_PRIMARY_KEY,
    SilverQuarantine,
)
from src.cleaning.rules.clinical import normalize_clinical_label
from src.cleaning.rules.dates import clean_date, normalize_date
from src.cleaning.rules.facilities import FacilityMatcher, get_facility_matcher
from src.cleaning.rules.names import (
    normalize_name,
    repair_mojibake,
    repair_name_inversion,
)
from src.cleaning.rules.sentinels import clean_sentinel, is_sentinel
from src.cleaning.rules.units import normalize_decimal_comma, normalize_unit
from src.cleaning.schemas import (
    CleaningAuditRecord,
    CleaningConfig,
    CleaningSummary,
    QuarantineRecord,
)
from src.ingestion.bronze import add_audit_columns
from src.ingestion.schemas import AUDIT_COLUMNS

logger = logging.getLogger(__name__)

PRIMARY_KEYS: dict[str, str] = {
    "patients": "patient_id",
    "encounters": "encounter_id",
    "conditions": "condition_id",
    "observations": "observation_id",
    "prescriptions": "prescription_id",
    "immunizations": "immunization_id",
}

DATE_COLUMNS: list[str] = [
    "birth_date",
    "start_date",
    "end_date",
    "onset_date",
    "prescribed_date",
    "occurrence_date",
]

SENTINEL_TARGET_COLUMNS: list[str] = [
    "phone_number",
    "quantity",
    "value_numeric",
    "duration_days",
    "address_city",
]

MOJIBAKE_TARGET_COLUMNS: list[str] = [
    "family_name",
    "given_name",
    "address_city",
    "facility_name",
    "reason_display",
    "icd10_display",
]

CLINICAL_TABLES: list[str] = [
    "patients",
    "encounters",
    "conditions",
    "observations",
    "prescriptions",
    "immunizations",
]

DEFAULT_FIXED_TIMESTAMP: str = "2026-11-07T00:00:00Z"


class SilverCleaningEngine:
    """Moteur central d'exécution des règles de nettoyage vers la couche Silver."""

    def __init__(
        self,
        config: CleaningConfig | None = None,
        catalog: CleaningRulesCatalog | None = None,
        audit_logger: CleaningAuditLogger | None = None,
        quarantine: SilverQuarantine | None = None,
    ) -> None:
        self.config = config or CleaningConfig()
        self.catalog = catalog or load_catalog(self.config.rules_config_path)
        self.audit_logger = audit_logger or CleaningAuditLogger()
        self.quarantine = quarantine or SilverQuarantine()
        self.facility_matcher: FacilityMatcher = get_facility_matcher(
            self.config.reference_geography_path
        )

    def clean_table(
        self,
        arg1: str | pd.DataFrame | None = None,
        arg2: pd.DataFrame | str | None = None,
        table_name: str | None = None,
        df: pd.DataFrame | None = None,
        source_file: str = "",
        fixed_timestamp: str | None = None,
    ) -> tuple[pd.DataFrame, list[CleaningAuditRecord], list[QuarantineRecord]]:
        """Nettoie une table selon les règles déclaratives et isole les lignes non résolvables.

        Supporte indifféremment (table_name, df), (df, table_name) ou les arguments nommés.
        Retourne : (cleaned_df, audit_records_de_cette_table, quarantine_records_de_cette_table).
        """
        if df is not None and table_name is not None:
            t_name = table_name
            df_in = df
        elif isinstance(arg1, str):
            t_name = arg1
            df_in = arg2 if isinstance(arg2, pd.DataFrame) else (df or pd.DataFrame())
        elif isinstance(arg1, pd.DataFrame):
            df_in = arg1
            t_name = str(arg2 or table_name or "unknown")
        elif table_name is not None:
            t_name = table_name
            df_in = (
                df
                if df is not None
                else (arg2 if isinstance(arg2, pd.DataFrame) else pd.DataFrame())
            )
        elif df is not None:
            df_in = df
            t_name = str(arg1 or "unknown")
        else:
            t_name = "unknown"
            df_in = pd.DataFrame()

        table_name = t_name

        table_audit: list[CleaningAuditRecord] = []
        table_quar: list[QuarantineRecord] = []

        if df_in.empty:
            return df_in.copy(), table_audit, table_quar

        df = df_in.copy()
        src_file = source_file or f"{table_name}.parquet"

        # 1. Vérification et injection des 4 colonnes d'audit obligatoires
        missing_audit = [col for col in AUDIT_COLUMNS if col not in df.columns]
        if missing_audit:
            df = add_audit_columns(df, source_file=src_file, ingested_at=fixed_timestamp)

        # 2. Vérification de la clé primaire (ERR_MISSING_PRIMARY_KEY)
        pk_col = PRIMARY_KEYS.get(table_name)
        rows_to_drop_idx: set[int] = set()

        if pk_col and pk_col in df.columns:
            for idx, val in df[pk_col].items():
                if _is_none_or_nan(val) or str(val).strip() == "":
                    row_dict = df.loc[idx].to_dict()
                    qrec = self.quarantine.quarantine_record(
                        table_name=table_name,
                        source_row=int(df.loc[idx].get("source_row", idx)),
                        source_file=str(df.loc[idx].get("source_file", src_file)),
                        reason_code=ERR_MISSING_PRIMARY_KEY,
                        error_message=f"Clé primaire '{pk_col}' manquante ou nulle",
                        raw_record=row_dict,
                        quarantined_at=fixed_timestamp,
                    )
                    table_quar.append(qrec)
                    rows_to_drop_idx.add(idx)

        # 3. Vérification des dates calendaires impossibles (ERR_DATE_MALFORMED)
        active_date_cols = [c for c in DATE_COLUMNS if c in df.columns]
        for idx in df.index:
            if idx in rows_to_drop_idx:
                continue
            row_series = df.loc[idx]
            for dcol in active_date_cols:
                dval = row_series[dcol]
                if _is_none_or_nan(dval) or is_sentinel(dval):
                    continue
                if table_name == "patients" and dcol == "birth_date":
                    res_chk = clean_date(dval, ref_year=self.config.default_ref_year)
                else:
                    res_chk = normalize_date(dval, raise_on_error=False)

                if res_chk.metadata.get("error") == ERR_DATE_MALFORMED:
                    qrec = self.quarantine.quarantine_record(
                        table_name=table_name,
                        source_row=int(row_series.get("source_row", idx)),
                        source_file=str(row_series.get("source_file", src_file)),
                        reason_code=ERR_DATE_MALFORMED,
                        error_message=f"Date calendaire non résolvable '{dval}' dans '{dcol}'",
                        raw_record=row_series.to_dict(),
                        quarantined_at=fixed_timestamp,
                    )
                    table_quar.append(qrec)
                    rows_to_drop_idx.add(idx)
                    break

        if rows_to_drop_idx:
            df = df.drop(index=list(rows_to_drop_idx))

        if df.empty:
            return df, table_audit, table_quar

        # 4. Nettoyage cellule par cellule des lignes valides
        rows_data: list[dict[str, Any]] = df.to_dict(orient="records")

        for row in rows_data:
            s_row = int(row.get("source_row", 0))

            # A. Codes Sentinelles (RULE-SENT-001)
            for col in SENTINEL_TARGET_COLUMNS:
                if col in row:
                    val = row[col]
                    if is_sentinel(val):
                        clean_s = clean_sentinel(val)
                        if clean_s.is_modified:
                            arec = self.audit_logger.log_change(
                                table_name=table_name,
                                source_row=s_row,
                                column_name=col,
                                original_value=val,
                                cleaned_value=None,
                                rule_applied="RULE-SENT-001",
                                timestamp=fixed_timestamp,
                            )
                            if arec:
                                table_audit.append(arec)
                            row[col] = None

            # B. Mojibake (RULE-ENCO-001)
            for col in MOJIBAKE_TARGET_COLUMNS:
                if col in row:
                    val = row[col]
                    if not _is_none_or_nan(val):
                        res_m = repair_mojibake(val)
                        if res_m.is_modified:
                            arec = self.audit_logger.log_change(
                                table_name=table_name,
                                source_row=s_row,
                                column_name=col,
                                original_value=val,
                                cleaned_value=res_m.cleaned_value,
                                rule_applied="RULE-ENCO-001",
                                timestamp=fixed_timestamp,
                            )
                            if arec:
                                table_audit.append(arec)
                            row[col] = res_m.cleaned_value

            # C. Traitements spécifiques 'patients'
            if table_name == "patients":
                # Inversion Nom / Prénom (RULE-NAME-002)
                if "family_name" in row and "given_name" in row:
                    orig_fam = row["family_name"]
                    orig_giv = row["given_name"]
                    rfam, rgiv = repair_name_inversion(orig_fam, orig_giv)
                    if rfam.is_modified:
                        arec = self.audit_logger.log_change(
                            table_name=table_name,
                            source_row=s_row,
                            column_name="family_name",
                            original_value=orig_fam,
                            cleaned_value=rfam.cleaned_value,
                            rule_applied="RULE-NAME-002",
                            timestamp=fixed_timestamp,
                        )
                        if arec:
                            table_audit.append(arec)
                        row["family_name"] = rfam.cleaned_value
                    if rgiv.is_modified:
                        arec = self.audit_logger.log_change(
                            table_name=table_name,
                            source_row=s_row,
                            column_name="given_name",
                            original_value=orig_giv,
                            cleaned_value=rgiv.cleaned_value,
                            rule_applied="RULE-NAME-002",
                            timestamp=fixed_timestamp,
                        )
                        if arec:
                            table_audit.append(arec)
                        row["given_name"] = rgiv.cleaned_value

                # Normalisation casse et Unicode NFC (RULE-NAME-001)
                for col in ("family_name", "given_name"):
                    if col in row:
                        val = row[col]
                        if not _is_none_or_nan(val):
                            res_n = normalize_name(val)
                            if res_n.is_modified:
                                arec = self.audit_logger.log_change(
                                    table_name=table_name,
                                    source_row=s_row,
                                    column_name=col,
                                    original_value=val,
                                    cleaned_value=res_n.cleaned_value,
                                    rule_applied="RULE-NAME-001",
                                    timestamp=fixed_timestamp,
                                )
                                if arec:
                                    table_audit.append(arec)
                                row[col] = res_n.cleaned_value

                # Date de naissance et âges approximatifs (RULE-DATE-001 & RULE-DATE-002)
                if "birth_date" in row:
                    val = row["birth_date"]
                    if not _is_none_or_nan(val) and not is_sentinel(val):
                        res_d = clean_date(val, ref_year=self.config.default_ref_year)
                        if res_d.is_modified:
                            arec = self.audit_logger.log_change(
                                table_name=table_name,
                                source_row=s_row,
                                column_name="birth_date",
                                original_value=val,
                                cleaned_value=res_d.cleaned_value,
                                rule_applied=res_d.rule_id,
                                timestamp=fixed_timestamp,
                            )
                            if arec:
                                table_audit.append(arec)
                            row["birth_date"] = res_d.cleaned_value

            # D. Dates pour les autres tables (RULE-DATE-001)
            else:
                for col in (
                    "start_date",
                    "end_date",
                    "onset_date",
                    "prescribed_date",
                    "occurrence_date",
                ):
                    if col in row:
                        val = row[col]
                        if not _is_none_or_nan(val) and not is_sentinel(val):
                            res_d = normalize_date(val, raise_on_error=False)
                            if res_d.is_modified:
                                arec = self.audit_logger.log_change(
                                    table_name=table_name,
                                    source_row=s_row,
                                    column_name=col,
                                    original_value=val,
                                    cleaned_value=res_d.cleaned_value,
                                    rule_applied=res_d.rule_id,
                                    timestamp=fixed_timestamp,
                                )
                                if arec:
                                    table_audit.append(arec)
                                row[col] = res_d.cleaned_value

            # E. Traitements spécifiques 'observations' (RULE-MEAS-001 & RULE-MEAS-002)
            if table_name == "observations":
                for col in ("value_string", "value_numeric", "value_quantity"):
                    if col in row:
                        val = row[col]
                        if not _is_none_or_nan(val):
                            res_c = normalize_decimal_comma(val)
                            if res_c.is_modified:
                                arec = self.audit_logger.log_change(
                                    table_name=table_name,
                                    source_row=s_row,
                                    column_name=col,
                                    original_value=val,
                                    cleaned_value=res_c.cleaned_value,
                                    rule_applied="RULE-MEAS-001",
                                    timestamp=fixed_timestamp,
                                )
                                if arec:
                                    table_audit.append(arec)
                                row[col] = res_c.cleaned_value

                if "value_unit" in row:
                    val_u = row["value_unit"]
                    val_n = row.get("value_numeric")
                    l_code = row.get("loinc_code")
                    res_u = normalize_unit(val_u, val_numeric=val_n, loinc_code=l_code)
                    if res_u.is_modified:
                        arec = self.audit_logger.log_change(
                            table_name=table_name,
                            source_row=s_row,
                            column_name="value_unit",
                            original_value=val_u,
                            cleaned_value=res_u.cleaned_value,
                            rule_applied="RULE-MEAS-002",
                            timestamp=fixed_timestamp,
                        )
                        if arec:
                            table_audit.append(arec)
                        row["value_unit"] = res_u.cleaned_value

                    if (
                        res_u.metadata.get("bp_safety") == "multiplied_by_10"
                        and "value_numeric" in row
                    ):
                        old_num = row["value_numeric"]
                        new_num = res_u.metadata["converted_numeric"]
                        if not _values_are_equal(old_num, new_num):
                            arec = self.audit_logger.log_change(
                                table_name=table_name,
                                source_row=s_row,
                                column_name="value_numeric",
                                original_value=old_num,
                                cleaned_value=new_num,
                                rule_applied="RULE-MEAS-002",
                                timestamp=fixed_timestamp,
                            )
                            if arec:
                                table_audit.append(arec)
                            row["value_numeric"] = new_num

            # F. Libellés cliniques (RULE-CLIN-001)
            if table_name in ("encounters", "conditions"):
                for col in ("reason_display", "icd10_display", "snomed_display"):
                    if col in row:
                        val = row[col]
                        if not _is_none_or_nan(val):
                            res_cl = normalize_clinical_label(val)
                            if res_cl.is_modified:
                                arec = self.audit_logger.log_change(
                                    table_name=table_name,
                                    source_row=s_row,
                                    column_name=col,
                                    original_value=val,
                                    cleaned_value=res_cl.cleaned_value,
                                    rule_applied="RULE-CLIN-001",
                                    timestamp=fixed_timestamp,
                                )
                                if arec:
                                    table_audit.append(arec)
                                row[col] = res_cl.cleaned_value

            # G. Rapprochement des formations sanitaires (RULE-FACI-001)
            if table_name in ("encounters", "immunizations") and "facility_name" in row:
                val = row["facility_name"]
                if not _is_none_or_nan(val):
                    res_f = self.facility_matcher.match(val)
                    if res_f.is_modified:
                        arec = self.audit_logger.log_change(
                            table_name=table_name,
                            source_row=s_row,
                            column_name="facility_name",
                            original_value=val,
                            cleaned_value=res_f.cleaned_value,
                            rule_applied="RULE-FACI-001",
                            timestamp=fixed_timestamp,
                        )
                        if arec:
                            table_audit.append(arec)
                        row["facility_name"] = res_f.cleaned_value

        cleaned_df = pd.DataFrame(rows_data, columns=df.columns)
        return cleaned_df, table_audit, table_quar

    def clean_directory(
        self,
        bronze_dir: Path | str,
        silver_dir: Path | str,
        quarantine_dir: Path | str = Path("data/quarantine"),
        dry_run: bool = False,
        fixed_timestamp: str | None = None,
    ) -> CleaningSummary:
        """Nettoie l'ensemble des tables cliniques d'un répertoire Bronze vers Silver."""
        t_start = time.time()
        bronze_path = Path(bronze_dir)
        silver_path = Path(silver_dir)
        quarantine_path = Path(quarantine_dir)

        if fixed_timestamp is None:
            fixed_timestamp = DEFAULT_FIXED_TIMESTAMP

        # Détection de repli vers data/degraded/ si Bronze est vide
        effective_source = bronze_path
        parquet_in_bronze = list(bronze_path.glob("*.parquet")) if bronze_path.exists() else []
        if not parquet_in_bronze:
            fallback = Path("data/degraded")
            if fallback.exists() and list(fallback.glob("*.parquet")):
                effective_source = fallback
                logger.info(
                    "Répertoire Bronze vide : utilisation automatique de %s",
                    effective_source,
                )

        if not effective_source.exists():
            raise FileNotFoundError(f"Répertoire source introuvable : {effective_source}")

        tables_processed = 0
        rows_processed = 0

        # Identifier les tables cibles à nettoyer
        all_parquets = sorted(effective_source.glob("*.parquet"))
        table_files: list[Path] = []
        for c_tbl in CLINICAL_TABLES:
            f = effective_source / f"{c_tbl}.parquet"
            if f.exists():
                table_files.append(f)

        # Ajouter les éventuelles autres tables non listées
        for p in all_parquets:
            if p.name in (
                "alterations_log.parquet",
                "cleaning_audit_log.parquet",
                "silver_quarantine.parquet",
            ):
                continue
            if p not in table_files:
                table_files.append(p)

        for tbl_file in table_files:
            table_name = tbl_file.stem
            df = pd.read_parquet(tbl_file)
            rows_processed += len(df)

            cleaned_df, _, _ = self.clean_table(
                table_name=table_name,
                df=df,
                source_file=tbl_file.name,
                fixed_timestamp=fixed_timestamp,
            )

            if not dry_run:
                silver_path.mkdir(parents=True, exist_ok=True)
                # Tri déterministe par clé primaire ou source_row
                pk = PRIMARY_KEYS.get(table_name)
                if pk and pk in cleaned_df.columns:
                    cleaned_df = cleaned_df.sort_values(by=[pk]).reset_index(drop=True)
                elif "source_row" in cleaned_df.columns:
                    cleaned_df = cleaned_df.sort_values(by=["source_row"]).reset_index(drop=True)

                out_file = silver_path / f"{table_name}.parquet"
                cleaned_df.to_parquet(
                    out_file,
                    index=False,
                    compression="snappy",
                    engine="pyarrow",
                )

            tables_processed += 1

        if not dry_run:
            silver_path.mkdir(parents=True, exist_ok=True)
            quarantine_path.mkdir(parents=True, exist_ok=True)
            self.audit_logger.save(silver_path)
            self.quarantine.save(quarantine_path)

        duration = time.time() - t_start
        return CleaningSummary(
            tables_processed=tables_processed,
            rows_processed=rows_processed,
            modifications_count=self.audit_logger.records_count,
            quarantined_count=self.quarantine.quarantined_count,
            duration_seconds=round(duration, 2),
        )


# Alias de conformité
CleaningEngine = SilverCleaningEngine
