"""Tests unitaires, cas limites et d'idempotence pour le moteur de nettoyage Silver (Étape 7).

Couvre l'ensemble des composants de Milestone 1 :
- Chargement et consultation du catalogue déclaratif YAML (CleaningRulesCatalog)
- Schémas Pydantic (RuleResult, CleaningAuditRecord, QuarantineRecord, CleaningSummary)
- Normalisation des dates et déduction d'âges approximatifs (VAL-003)
- Patronymes, casse, NFC, réparations Mojibake et désinversions de noms
- Virgules décimales, standardisation UCUM, sécurité BP et glycémie (VAL-007)
- Libellés cliniques et abréviations médicales françaises
- Rapprochement géographique des formations sanitaires togolaises (rapidfuzz)
- Détection et conversion des codes sentinelles hospitaliers (pd.NA / None)
- Vérification d'idempotence systématique sur toutes les règles
"""

from __future__ import annotations

import hashlib
import os
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from src.cleaning import (
    CleaningAuditRecord,
    CleaningConfig,
    CleaningRuleConfig,
    CleaningRulesCatalog,
    CleaningSummary,
    FacilityMatcher,
    QuarantineRecord,
    RuleResult,
    clean_date,
    clean_sentinel,
    convert_glycemia,
    get_facility_matcher,
    is_sentinel,
    load_catalog,
    match_facility,
    normalize_approximate_age,
    normalize_clinical_label,
    normalize_date,
    normalize_decimal_comma,
    normalize_name,
    normalize_unit,
    parse_approximate_age,
    repair_mojibake,
    repair_name_inversion,
)

IS_STRICT = os.environ.get("STRICT_E2E") == "1"

# Chemins des fichiers de référence
RULES_YAML_PATH = Path("config/cleaning_rules.yaml")
GEOGRAPHY_PATH = Path("data/reference/togo_health_geography.parquet")
ALTERATIONS_LOG_PATH = Path("data/degraded/alterations_log.parquet")
AUDIT_COLUMNS = ["source_file", "source_row", "ingested_at", "content_hash"]


def _require_audit_module() -> Any:
    """Importe dynamiquement le module du journal d'audit."""
    try:
        import src.cleaning.audit as audit_mod

        return audit_mod
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.cleaning.audit manquant : {exc}")
        pytest.skip(f"src.cleaning.audit en attente d'implémentation : {exc}")


def _require_quarantine_module() -> Any:
    """Importe dynamiquement le module de quarantaine Silver."""
    try:
        import src.cleaning.quarantine as quar_mod

        return quar_mod
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.cleaning.quarantine manquant : {exc}")
        pytest.skip(f"src.cleaning.quarantine en attente d'implémentation : {exc}")


def _require_engine_module() -> Any:
    """Importe dynamiquement le moteur de nettoyage Silver."""
    try:
        import src.cleaning.engine as eng_mod

        return eng_mod
    except ImportError as exc:
        if IS_STRICT:
            pytest.fail(f"Module src.cleaning.engine manquant : {exc}")
        pytest.skip(f"src.cleaning.engine en attente d'implémentation : {exc}")


# ==============================================================================
# 1. Tests du Catalogue Déclaratif et des Schémas
# ==============================================================================


def test_catalog_loading_from_yaml() -> None:
    """Vérifie le chargement exhaustif du catalogue YAML et la conformité des règles."""
    catalog = load_catalog(RULES_YAML_PATH)
    assert len(catalog.rules) >= 10

    # Vérification des catégories obligatoires
    categories = {r.category for r in catalog.rules}
    expected_categories = {
        "date",
        "name",
        "encoding",
        "measurement",
        "clinical",
        "facility",
        "sentinel",
    }
    assert expected_categories.issubset(categories)

    # Récupération par ID
    rule_date = catalog.get_rule("RULE-DATE-001")
    assert rule_date is not None
    assert rule_date.name == "Normalisation des dates multi-formats"
    assert "patients" in rule_date.target_tables

    # Filtrage par table et par colonne
    rules_for_patients = catalog.get_rules_for_table("patients")
    assert len(rules_for_patients) >= 4
    rules_for_birth_date = catalog.get_rules_for_column("patients", "birth_date")
    assert any(r.rule_id == "RULE-DATE-001" for r in rules_for_birth_date)
    assert any(r.rule_id == "RULE-DATE-002" for r in rules_for_birth_date)


def test_schemas_validation() -> None:
    """Vérifie la robustesse des modèles Pydantic de nettoyage et d'audit."""
    # RuleResult
    res = RuleResult(cleaned_value="2024-01-01", is_modified=True, rule_id="RULE-DATE-001")
    assert res.cleaned_value == "2024-01-01"
    assert res.is_modified is True
    assert res.metadata == {}

    # CleaningAuditRecord avec conversion string uniforme
    audit = CleaningAuditRecord(
        table_name="patients",
        source_row=12,
        column_name="birth_date",
        original_value="01.07.61",
        cleaned_value="1961-07-01",
        rule_applied="RULE-DATE-001",
    )
    assert audit.table_name == "patients"
    assert audit.source_row == 12
    assert audit.original_value == "01.07.61"
    assert audit.cleaned_value == "1961-07-01"
    assert "T" in audit.timestamp

    # QuarantineRecord
    quarantine = QuarantineRecord(
        table_name="patients",
        source_row=45,
        source_file="patients.csv",
        reason_code="ERR_DATE_MALFORMED",
        error_message="Date 31/02/2024 inexistante",
        raw_record={"patient_id": "P001", "birth_date": "31/02/2024"},
    )
    assert quarantine.reason_code == "ERR_DATE_MALFORMED"
    assert quarantine.raw_record["patient_id"] == "P001"

    # CleaningRuleConfig & CleaningConfig
    rule_cfg = CleaningRuleConfig(
        rule_id="RULE-TEST-001",
        name="Règle de test",
        category="test",
        description="Description de test",
    )
    assert rule_cfg.rule_id == "RULE-TEST-001"

    config = CleaningConfig(default_ref_year=2024)
    assert config.default_ref_year == 2024
    assert config.quarantine_on_error is True

    # CleaningRulesCatalog instance check
    catalog_inst = CleaningRulesCatalog(rules=[rule_cfg])
    assert len(catalog_inst.rules) == 1

    # FacilityMatcher instance check
    matcher_inst = FacilityMatcher(GEOGRAPHY_PATH)
    assert matcher_inst.is_loaded

    # CleaningSummary
    summary = CleaningSummary(
        tables_processed=6,
        rows_processed=7026,
        modifications_count=1051,
        quarantined_count=0,
        duration_seconds=2.45,
    )
    assert summary.tables_processed == 6
    assert summary.modifications_count == 1051


# ==============================================================================
# 2. Tests des Règles de Dates et Âges Approximatifs (VAL-003)
# ==============================================================================


@pytest.mark.parametrize(
    ("raw_date", "expected_iso"),
    [
        ("2024-05-24", "2024-05-24"),  # ISO déjà propre
        ("19/09/2017", "2017-09-19"),  # DD/MM/YYYY
        ("15-11-2012", "2012-11-15"),  # DD-MM-YYYY
        ("2017/09/19", "2017-09-19"),  # YYYY/MM/DD
        ("15.09.2006", "2006-09-15"),  # DD.MM.YYYY
        ("14122025", "2025-12-14"),  # DDMMYYYY compact
        ("06021985", "1985-02-06"),  # DDMMYYYY compact
        ("01.07.61", "1961-07-01"),  # 2-digit pivot > 25 -> 1961
        ("24.05.24", "2024-05-24"),  # 2-digit pivot <= 25 -> 2024
        ("18/08/95", "1995-08-18"),  # 2-digit pivot > 25 -> 1995
        ("07/04/25", "2025-04-07"),  # 2-digit pivot <= 25 -> 2025
        ("15.09.06", "2006-09-15"),  # 2-digit pivot <= 25 -> 2006
    ],
)
def test_normalize_date_formats(raw_date: str, expected_iso: str) -> None:
    """Vérifie la conversion robuste des différents formats de dates vers ISO 8601."""
    res = normalize_date(raw_date)
    assert res.cleaned_value == expected_iso
    if raw_date != expected_iso:
        assert res.is_modified is True
        assert res.rule_id == "RULE-DATE-001"
    else:
        assert res.is_modified is False


def test_normalize_date_invalid_calendar() -> None:
    """Vérifie qu'une date calendairement aberrante (ex. 31/02) génère une erreur tracée."""
    res = normalize_date("31/02/2024", raise_on_error=False)
    assert res.is_modified is False
    assert res.metadata.get("error") == "ERR_DATE_MALFORMED"

    with pytest.raises(ValueError, match="invalide"):
        normalize_date("31/02/2024", raise_on_error=True)


@pytest.mark.parametrize(
    ("approx_text", "expected_birth_date", "expected_age"),
    [
        ("environ 10 ans", "2014-07-01", 10),
        ("~ 68 ans", "1956-07-01", 68),
        ("vers 49 ans", "1975-07-01", 49),
        ("env. 38 ans", "1986-07-01", 38),
        ("21 ans env.", "2003-07-01", 21),
        ("né vers 2022", "2022-07-01", 2),
        ("vers 7 ans", "2017-07-01", 7),
        ("environ 1 ans", "2023-07-01", 1),
    ],
)
def test_approximate_age_val003(
    approx_text: str,
    expected_birth_date: str,
    expected_age: int,
) -> None:
    """Vérifie la déduction au 1er juillet et le positionnement des flags VAL-003."""
    parsed = parse_approximate_age(approx_text, ref_year=2024)
    assert parsed is not None
    assert parsed["birth_date"] == expected_birth_date
    assert parsed["derived_age"] == expected_age
    assert parsed["is_estimated_birth_date"] is True
    assert parsed["estimated_age_flag"] is True
    assert parsed["age_precision"] == "approximate-year"

    # Test via normalize_approximate_age et clean_date
    res_norm = normalize_approximate_age(approx_text, ref_year=2024)
    assert res_norm.cleaned_value == expected_birth_date
    assert res_norm.is_modified is True
    assert res_norm.rule_id == "RULE-DATE-002"

    res_clean = clean_date(approx_text, ref_year=2024)
    assert res_clean.cleaned_value == expected_birth_date
    assert res_clean.metadata["estimated_age_flag"] is True


def test_date_idempotence() -> None:
    """Vérifie l'idempotence stricte des fonctions de dates."""
    initial = "01.07.61"
    first_pass = normalize_date(initial)
    assert first_pass.cleaned_value == "1961-07-01"
    assert first_pass.is_modified is True

    # Deuxième passage sur la valeur nettoyée : aucune modification
    second_pass = normalize_date(first_pass.cleaned_value)
    assert second_pass.cleaned_value == "1961-07-01"
    assert second_pass.is_modified is False


# ==============================================================================
# 3. Tests des Patronymes, Casse, Mojibake et Inversions
# ==============================================================================


def test_normalize_name() -> None:
    """Vérifie la normalisation NFC, suppression des espaces et casse togolais."""
    assert normalize_name("  dzifa   sanvee  ").cleaned_value == "Dzifa Sanvee"
    assert normalize_name("mensah", uppercase=True).cleaned_value == "MENSAH"
    assert normalize_name("mazalo d'almeida").cleaned_value == "Mazalo d'Almeida"
    assert normalize_name("agoè-nyivé").cleaned_value == "Agoè-Nyivé"
    assert normalize_name(None).cleaned_value is None


@pytest.mark.parametrize(
    ("mojibake_str", "expected_fixed"),
    [
        ("HÃ´unkpatin", "Hôunkpatin"),
        ("QuashiÃ©", "Quashié"),
        ("AziablÃ©", "Aziablé"),
        ("MÃ©nsah", "Ménsah"),
        ("DogbÃ©", "Dogbé"),
        ("FÃ´li", "Fôli"),
        ("SantÃ©", "Santé"),
    ],
)
def test_repair_mojibake(mojibake_str: str, expected_fixed: str) -> None:
    """Vérifie la détection et restauration déterministe des Mojibakes Latin-1/UTF-8."""
    res = repair_mojibake(mojibake_str)
    assert res.cleaned_value == expected_fixed
    assert res.is_modified is True
    assert res.rule_id == "RULE-ENCO-001"

    # Idempotence
    res_again = repair_mojibake(res.cleaned_value)
    assert res_again.cleaned_value == expected_fixed
    assert res_again.is_modified is False


@pytest.mark.parametrize(
    ("given_name", "altered_family_name", "expected_family_name"),
    [
        ("Dzifa", "Dzifa Sanvee", "Sanvee"),
        ("Bassirou", "Bassirou Sambiani", "Sambiani"),
        ("Atsu", "Atsu Houenou", "Houenou"),
        ("Yao", "Yao Esso", "Esso"),
        ("Folly", "Folly Mawussi", "Mawussi"),
        ("Dela", "Dela Koffi", "Koffi"),
        ("Balkissa", "Balkissa Kombaté", "Kombaté"),
        ("Mazalo", "Mazalo d'Almeida", "d'Almeida"),
    ],
)
def test_repair_name_inversion(
    given_name: str,
    altered_family_name: str,
    expected_family_name: str,
) -> None:
    """Vérifie l'extraction du nom de famille authentique en cas de préfixation du prénom."""
    fam_res, giv_res = repair_name_inversion(altered_family_name, given_name)
    assert fam_res.cleaned_value == expected_family_name
    assert fam_res.is_modified is True
    assert fam_res.rule_id == "RULE-NAME-002"
    assert giv_res.cleaned_value == given_name
    assert giv_res.is_modified is False

    # Idempotence
    fam_second, giv_second = repair_name_inversion(fam_res.cleaned_value, given_name)
    assert fam_second.cleaned_value == expected_family_name
    assert fam_second.is_modified is False


# ==============================================================================
# 4. Tests des Unités Cliniques, Virgules Décimales et VAL-007
# ==============================================================================


def test_normalize_decimal_comma() -> None:
    """Vérifie la conversion du séparateur décimal virgule francophone."""
    assert normalize_decimal_comma("38,5").cleaned_value == "38.5"
    assert normalize_decimal_comma("38,5", as_float=True).cleaned_value == 38.5
    assert normalize_decimal_comma("1,85").cleaned_value == "1.85"

    # Déjà point
    res = normalize_decimal_comma("38.5")
    assert res.cleaned_value == "38.5"
    assert res.is_modified is False

    # Valeur numérique float directe
    res_num = normalize_decimal_comma(38.5)
    assert res_num.cleaned_value == 38.5
    assert res_num.is_modified is False


@pytest.mark.parametrize(
    ("raw_unit", "expected_ucum"),
    [
        ("°C", "Cel"),
        ("deg C", "Cel"),
        ("degC", "Cel"),
        ("C", "Cel"),
        ("mmHg", "mm[Hg]"),
        ("{breaths}/min_non_std", "{breaths}/min"),
        ("wk_non_std", "wk"),
        ("g/L_non_std", "g/L"),
        ("g/l", "g/L"),
        ("mmol/l", "mmol/L"),
        ("kilos", "kg"),
        ("KG", "kg"),
    ],
)
def test_normalize_unit_ucum(raw_unit: str, expected_ucum: str) -> None:
    """Vérifie la standardisation vers le système international UCUM."""
    res = normalize_unit(raw_unit)
    assert res.cleaned_value == expected_ucum
    assert res.is_modified is True
    assert res.rule_id == "RULE-MEAS-002"

    # Idempotence
    assert normalize_unit(res.cleaned_value).is_modified is False


def test_blood_pressure_magnitude_safety() -> None:
    """Vérifie la règle de sécurité clinique de magnitude cmHg vs mmHg."""
    # Cas 1 : Magnitude élevée (>= 50) -> relabel simple sans altération numérique
    res_high = normalize_unit("cmHg", val_numeric=148.0)
    assert res_high.cleaned_value == "mm[Hg]"
    assert res_high.is_modified is True
    assert res_high.metadata["bp_safety"] == "relabel_only"
    assert res_high.metadata["converted_numeric"] == 148.0

    # Cas 2 : Magnitude faible (< 30) -> vraie mesure cmHg, multiplication par 10
    res_low = normalize_unit("cmHg", val_numeric=14.8)
    assert res_low.cleaned_value == "mm[Hg]"
    assert res_low.is_modified is True
    assert res_low.metadata["bp_safety"] == "multiplied_by_10"
    assert res_low.metadata["converted_numeric"] == 148.0


def test_loinc_unit_inference_and_qualitative() -> None:
    """Vérifie l'inférence par code LOINC et la suppression d'unité pour tests qualitatifs."""
    # Inférence pour observation quantitative sans unité
    res_temp = normalize_unit("", loinc_code="8310-5")
    assert res_temp.cleaned_value == "Cel"
    assert res_temp.is_modified is True
    assert res_temp.metadata["inferred_from_loinc"] == "8310-5"

    res_pas = normalize_unit(None, loinc_code="8480-6")
    assert res_pas.cleaned_value == "mm[Hg]"
    assert res_pas.is_modified is True

    # Test qualitatif (TDR Palu) avec résidu parasite 'nan_non_std'
    res_tdr = normalize_unit("nan_non_std", loinc_code="58900-2")
    assert res_tdr.cleaned_value is None
    assert res_tdr.is_modified is True


def test_convert_glycemia_val007() -> None:
    """Vérifie les conversions biologiques de glycémie conformément à VAL-007."""
    # g/L vers mmol/L (facteur 5.551)
    res_mmol = convert_glycemia(1.0, from_unit="g/L", to_unit="mmol/L")
    assert res_mmol.cleaned_value == 5.55
    assert res_mmol.is_modified is True

    # mmol/L vers g/L
    res_gl = convert_glycemia(5.551, from_unit="mmol/L", to_unit="g/L")
    assert res_gl.cleaned_value == 1.0

    # mg/dL vers g/L
    res_mg = convert_glycemia(100.0, from_unit="mg/dL", to_unit="g/L")
    assert res_mg.cleaned_value == 1.0


# ==============================================================================
# 5. Tests des Libellés Cliniques et Abréviations Françaises
# ==============================================================================


@pytest.mark.parametrize(
    ("altered_label", "expected_canonical"),
    [
        ("Maladie par le VIH, sans précision (forme libre)", "Maladie par le VIH, sans précision"),
        (
            "Surveillance d'une première grossesse normale (forme libre)",
            "Surveillance d'une première grossesse normale",
        ),
        ("palu simple", "Paludisme"),
        ("accès palustre", "Paludisme"),
        ("palu grave", "Paludisme"),
        ("susp. palu", "Paludisme"),
        ("HTA stade 1", "Hypertension artérielle"),
        ("hta essentielle", "Hypertension artérielle"),
        ("crise de tension", "Hypertension artérielle"),
        ("GEA fébrile", "Gastro-entérite aiguë"),
        ("syndrome de diarrhée", "Gastro-entérite aiguë"),
        ("gastro aiguë", "Gastro-entérite aiguë"),
        ("IRA haute", "Infection respiratoire aiguë"),
        ("IRA fébrile", "Infection respiratoire aiguë"),
        ("infection respiratoire", "Infection respiratoire aiguë"),
        ("Susp. TB", "Tuberculose"),
        ("suspicion BK", "Tuberculose"),
    ],
)
def test_normalize_clinical_label(altered_label: str, expected_canonical: str) -> None:
    """Vérifie le nettoyage des suffixes et l'expansion des abréviations médicales."""
    res = normalize_clinical_label(altered_label)
    assert res.cleaned_value == expected_canonical
    assert res.is_modified is True
    assert res.rule_id == "RULE-CLIN-001"

    # Idempotence
    res_again = normalize_clinical_label(res.cleaned_value)
    assert res_again.cleaned_value == expected_canonical
    assert res_again.is_modified is False


# ==============================================================================
# 6. Tests du Rapprochement Géographique des Formations Sanitaires
# ==============================================================================


def test_facility_matcher_loaded() -> None:
    """Vérifie le chargement effectif du référentiel togolais de 185 structures."""
    matcher = get_facility_matcher(GEOGRAPHY_PATH)
    assert matcher.is_loaded
    assert len(matcher._names_list) == 185


@pytest.mark.parametrize(
    ("degraded_name", "expected_official"),
    [
        ("USP Agoè-Nyivé Centre (Annexe)", "USP Agoè-Nyivé Centre"),
        ("Centre Hôpital de District de Lomé Sud", "Hôpital de District de Lomé Sud"),
        ("CMS Anié Centre (Annexe)", "CMS Anié Centre"),
        ("Centre CMS Atakpamé Centre", "CMS Atakpamé Centre"),
        ("Centre USP Agou-Gadjépé Nord", "USP Agou-Gadjépé Nord"),
        ("CMS CMS Kodjoviakopé", "CMS Kodjoviakopé"),
        ("CMS Adidogome", "CMS Adidogomé"),
        ("USP Tohoun Nord (Annexe)", "USP Tohoun Nord"),
    ],
)
def test_facility_matching_success(degraded_name: str, expected_official: str) -> None:
    """Vérifie la réconciliation floue >= 80% et l'enrichissement en métadonnées officielles."""
    res = match_facility(degraded_name)
    assert res.cleaned_value == expected_official
    assert res.metadata["review_status"] == "matched"
    assert res.metadata["score"] >= 80.0
    assert "facility_id" in res.metadata
    assert "pyramid_level" in res.metadata
    assert "district_code" in res.metadata
    assert "region_code" in res.metadata

    # Idempotence : un nom déjà canonique ne change pas
    res_idemp = match_facility(res.cleaned_value)
    assert res_idemp.cleaned_value == expected_official
    assert res_idemp.is_modified is False


def test_facility_sub_threshold_review_tag() -> None:
    """Vérifie qu'un nom inconnu (< 80%) est marqué 'à revoir' sans altération (Principe #4)."""
    unknown_name = "Dispensaire Privé Inconnu de Kpalimé"
    res = match_facility(unknown_name, threshold=80.0)
    assert res.cleaned_value == unknown_name  # Inviolabilité du nom brut original
    assert res.is_modified is False
    assert res.metadata["review_status"] == "à revoir"
    assert res.metadata["score"] < 80.0


# ==============================================================================
# 7. Tests des Codes Sentinelles Hospitaliers
# ==============================================================================


@pytest.mark.parametrize(
    "sentinel_val",
    [
        "-1",
        "999",
        "-999",
        "9999",
        "NA",
        "ND",
        "N/A",
        "INCONNU",
        "?",
        "NULL",
        "NONE",
        -1,
        999.0,
        -999.0,
    ],
)
def test_clean_sentinel_detected(sentinel_val: object) -> None:
    """Vérifie la détection et conversion des codes sentinelles en None / pd.NA."""
    assert is_sentinel(sentinel_val) is True
    res = clean_sentinel(sentinel_val)
    assert res.cleaned_value is None
    assert res.is_modified is True
    assert res.rule_id == "RULE-SENT-001"
    assert res.metadata["sentinel_detected"] is True

    # Test avec use_pd_na
    res_pd = clean_sentinel(sentinel_val, use_pd_na=True)
    assert pd.isna(res_pd.cleaned_value)


@pytest.mark.parametrize(
    "valid_val",
    ["+228 90 12 34 56", 37.5, "Lomé", "Paludisme", 0, 10, "NORMAL"],
)
def test_clean_sentinel_untouched(valid_val: object) -> None:
    """Vérifie que les valeurs licites ne sont pas altérées par la règle des sentinelles."""
    assert is_sentinel(valid_val) is False
    res = clean_sentinel(valid_val)
    assert res.cleaned_value == valid_val
    assert res.is_modified is False


# ==============================================================================
# 8. Test E2E de Réversibilité sur Échantillon d'Altérations Réelles
# ==============================================================================


def test_reversibility_on_alterations_log() -> None:
    """Confronte les règles de nettoyage au journal officiel d'altérations de l'Étape 4."""
    if not ALTERATIONS_LOG_PATH.exists():
        pytest.skip(f"Fichier {ALTERATIONS_LOG_PATH} absent")

    df_alt = pd.read_parquet(ALTERATIONS_LOG_PATH)
    assert len(df_alt) == 1051

    # Évaluation sur dates (RULE-DATE-001) : compare avec la composante date YYYY-MM-DD
    dates_alt = df_alt[df_alt["rule_id"] == "RULE-DATE-001"]
    recovered_dates = 0
    for _, row in dates_alt.iterrows():
        res = clean_date(row["altered_value"])
        expected_date = str(row["original_value"])[:10]
        if res.cleaned_value == expected_date:
            recovered_dates += 1
    date_recovery_rate = recovered_dates / len(dates_alt)
    assert date_recovery_rate >= 0.99, f"Taux de restauration des dates : {date_recovery_rate:.2%}"

    # Évaluation sur formations sanitaires (RULE-FACI-001)
    faci_alt = df_alt[df_alt["rule_id"] == "RULE-FACI-001"]
    recovered_faci = 0
    tagged_review = 0
    for _, row in faci_alt.iterrows():
        res = match_facility(row["altered_value"])
        if res.cleaned_value == row["original_value"]:
            recovered_faci += 1
        elif res.metadata.get("review_status") == "à revoir":
            tagged_review += 1
    # 100% des cas sont soit restaurés fidèlement, soit correctement marqués 'à revoir' (Principe #4)
    assert recovered_faci + tagged_review == len(faci_alt)
    faci_recovery_rate = recovered_faci / len(faci_alt)
    assert faci_recovery_rate >= 0.85, (
        f"Taux de restauration des structures : {faci_recovery_rate:.2%}"
    )


# ==============================================================================
# 9. Tests d'Audit Logging (Feature 12 - AGENT.md Principe #5)
# ==============================================================================


def test_audit_logging_cell_modification() -> None:
    """Vérifie qu'une modification produit un enregistrement d'audit exhaustif."""
    audit_mod = _require_audit_module()
    AuditLogger = getattr(audit_mod, "AuditLogger", None)
    if not AuditLogger:
        pytest.skip("Classe AuditLogger manquante dans src.cleaning.audit")

    logger = AuditLogger()
    logger.log_modification(
        table_name="patients",
        source_row=12,
        column_name="birth_date",
        original_value="15/05/1990",
        cleaned_value="1990-05-15",
        rule_applied="RULE-DATE-001",
    )
    records = logger.get_records() if hasattr(logger, "get_records") else logger.records
    assert len(records) == 1
    rec = records[0]
    assert rec.column_name == "birth_date"
    assert rec.original_value == "15/05/1990"
    assert rec.cleaned_value == "1990-05-15"


def test_audit_logging_unmodified_not_logged() -> None:
    """Vérifie qu'une cellule inchangée ne produit aucune entrée d'audit."""
    audit_mod = _require_audit_module()
    AuditLogger = getattr(audit_mod, "AuditLogger", None)
    if not AuditLogger:
        pytest.skip("Classe AuditLogger manquante dans src.cleaning.audit")

    logger = AuditLogger()
    records = logger.get_records() if hasattr(logger, "get_records") else logger.records
    assert len(records) == 0


def test_audit_logging_parquet_persistence(tmp_path: Path) -> None:
    """Vérifie la sérialisation du journal d'audit au format Apache Parquet."""
    audit_mod = _require_audit_module()
    AuditLogger = getattr(audit_mod, "AuditLogger", None)
    if not AuditLogger:
        pytest.skip("Classe AuditLogger manquante dans src.cleaning.audit")

    logger = AuditLogger()
    logger.log_modification(
        table_name="patients",
        source_row=1,
        column_name="family_name",
        original_value="Dzifa Sanvee",
        cleaned_value="Sanvee",
        rule_applied="RULE-NAME-002",
    )
    out_file = tmp_path / "cleaning_audit_log.parquet"
    if hasattr(logger, "save_parquet"):
        logger.save_parquet(out_file)
    elif hasattr(logger, "save"):
        logger.save(out_file)
    else:
        pytest.skip("Méthode de sauvegarde Parquet manquante dans AuditLogger")

    assert out_file.exists()
    df = pd.read_parquet(out_file)
    assert len(df) == 1
    assert df.iloc[0]["rule_applied"] == "RULE-NAME-002"


def test_audit_logging_ndjson_persistence(tmp_path: Path) -> None:
    """Vérifie la sérialisation du journal d'audit au format NDJSON / JSONL."""
    audit_mod = _require_audit_module()
    AuditLogger = getattr(audit_mod, "AuditLogger", None)
    if not AuditLogger:
        pytest.skip("Classe AuditLogger manquante dans src.cleaning.audit")

    logger = AuditLogger()
    logger.log_modification(
        table_name="observations",
        source_row=5,
        column_name="value_string",
        original_value="38,5",
        cleaned_value="38.5",
        rule_applied="RULE-MEAS-001",
    )
    out_file = tmp_path / "cleaning_audit_log.jsonl"
    if hasattr(logger, "save_jsonl"):
        logger.save_jsonl(out_file)
    elif hasattr(logger, "save_ndjson"):
        logger.save_ndjson(out_file)
    else:
        pytest.skip("Méthode de sauvegarde NDJSON manquante dans AuditLogger")

    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "RULE-MEAS-001" in content


# ==============================================================================
# 10. Tests de Quarantaine Silver (Feature 13 - AGENT.md Principe #6)
# ==============================================================================


def test_quarantine_malformed_date(tmp_path: Path) -> None:
    """Isole une ligne avec date invalide '31/02/2024' vers la quarantaine."""
    quar_mod = _require_quarantine_module()
    QuarantineManager = getattr(quar_mod, "QuarantineManager", None)
    if not QuarantineManager:
        pytest.skip("Classe QuarantineManager manquante dans src.cleaning.quarantine")

    qm = QuarantineManager(quarantine_dir=tmp_path)
    qm.quarantine_row(
        table_name="encounters",
        source_row=7,
        source_file="encounters.parquet",
        reason_code="ERR_DATE_MALFORMED",
        error_message="Jour calendaire 31/02 invalide",
        raw_record={"encounter_id": "ENC007", "start_date": "31/02/2024"},
    )
    records = qm.get_records() if hasattr(qm, "get_records") else qm.records
    assert len(records) == 1
    assert records[0].reason_code == "ERR_DATE_MALFORMED"


def test_quarantine_missing_primary_key(tmp_path: Path) -> None:
    """Isole une ligne dont la clé primaire est absente avec ERR_MISSING_PRIMARY_KEY."""
    quar_mod = _require_quarantine_module()
    QuarantineManager = getattr(quar_mod, "QuarantineManager", None)
    if not QuarantineManager:
        pytest.skip("Classe QuarantineManager manquante dans src.cleaning.quarantine")

    qm = QuarantineManager(quarantine_dir=tmp_path)
    qm.quarantine_row(
        table_name="patients",
        source_row=99,
        source_file="patients.parquet",
        reason_code="ERR_MISSING_PRIMARY_KEY",
        error_message="patient_id absent",
        raw_record={"patient_id": None, "family_name": "Mensah"},
    )
    records = qm.get_records() if hasattr(qm, "get_records") else qm.records
    assert records[0].reason_code == "ERR_MISSING_PRIMARY_KEY"


def test_quarantine_non_blocking_batch() -> None:
    """Vérifie que la mise en quarantaine n'interrompt pas l'exécution du lot."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    engine = EngineCls()
    df_mixed = pd.DataFrame(
        {
            "patient_id": ["P1", None, "P3"],
            "family_name": ["Mensah", "Corrupt", "Lawson"],
            "birth_date": ["1990-01-01", "31/02/2024", "1985-05-12"],
            "source_file": ["p.parquet", "p.parquet", "p.parquet"],
            "source_row": [1, 2, 3],
            "ingested_at": ["2026-11-07T00:00:00Z"] * 3,
            "content_hash": ["h1", "h2", "h3"],
        }
    )
    cleaned_df, audit_recs, quar_recs = engine.clean_table("patients", df_mixed)
    assert len(cleaned_df) == 2
    assert len(quar_recs) >= 1


# ==============================================================================
# 11. Tests de Préservation du Lineage (Feature 14 - AGENT.md Principe #2)
# ==============================================================================


def test_lineage_columns_retained() -> None:
    """Vérifie la conservation stricte des 4 colonnes techniques d'audit dans la table nettoyée."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    engine = EngineCls()
    df_in = pd.DataFrame(
        {
            "patient_id": ["P1"],
            "family_name": ["Mensah"],
            "birth_date": ["1990-01-01"],
            "source_file": ["test_source.csv"],
            "source_row": [101],
            "ingested_at": ["2026-11-07T01:15:00Z"],
            "content_hash": ["sha256_mock_hash_12345"],
        }
    )
    cleaned_df, _, _ = engine.clean_table("patients", df_in)

    for col in AUDIT_COLUMNS:
        assert col in cleaned_df.columns, f"Colonne d'audit obligatoire manquante : {col}"
        assert cleaned_df.iloc[0][col] == df_in.iloc[0][col]


# ==============================================================================
# 12. Tests d'Idempotence et Déterminisme Silver (Feature 15 - AGENT.md Principe #3)
# ==============================================================================


def test_idempotence_zero_modifications_second_run() -> None:
    """Vérifie qu'une deuxième passe de nettoyage sur données Silver produit 0 modification."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    engine = EngineCls()
    df_dirty = pd.DataFrame(
        {
            "patient_id": ["P1"],
            "family_name": ["Dzifa Sanvee"],
            "given_name": ["Dzifa"],
            "birth_date": ["15/05/1990"],
            "source_file": ["test.parquet"],
            "source_row": [1],
            "ingested_at": ["2026-11-07T00:00:00Z"],
            "content_hash": ["h1"],
        }
    )

    cleaned_df_1, audit_1, _ = engine.clean_table("patients", df_dirty)
    assert len(audit_1) >= 1

    cleaned_df_2, audit_2, _ = engine.clean_table("patients", cleaned_df_1)
    assert len(audit_2) == 0, "Idempotence violée : modifications résiduelles lors de la 2ème passe"
    pd.testing.assert_frame_equal(cleaned_df_1, cleaned_df_2)


def test_idempotence_identical_parquet_hash(tmp_path: Path) -> None:
    """Vérifie la reproductibilité bit-à-bit SHA-256 de tous les fichiers Parquet générés."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    dir_run1 = tmp_path / "silver_run1"
    dir_run2 = tmp_path / "silver_run2"
    quar_run1 = tmp_path / "quar_run1"
    quar_run2 = tmp_path / "quar_run2"

    engine1 = EngineCls()
    engine2 = EngineCls()

    engine1.clean_directory(
        "data/degraded",
        dir_run1,
        quarantine_dir=quar_run1,
        fixed_timestamp="2026-11-07T00:00:00Z",
    )
    engine2.clean_directory(
        "data/degraded",
        dir_run2,
        quarantine_dir=quar_run2,
        fixed_timestamp="2026-11-07T00:00:00Z",
    )

    expected_files = [
        "cleaning_audit_log.parquet",
        "patients.parquet",
        "encounters.parquet",
        "conditions.parquet",
        "observations.parquet",
        "prescriptions.parquet",
        "immunizations.parquet",
    ]
    for fname in expected_files:
        p1 = dir_run1 / fname
        p2 = dir_run2 / fname
        assert p1.exists(), f"Fichier manquant dans run1: {fname}"
        assert p2.exists(), f"Fichier manquant dans run2: {fname}"
        h1 = hashlib.sha256(p1.read_bytes()).hexdigest()
        h2 = hashlib.sha256(p2.read_bytes()).hexdigest()
        assert h1 == h2, f"Échec d'idempotence bit-à-bit sur {fname}: {h1} != {h2}"

    # Vérification de silver_quarantine.parquet si présent
    q1 = quar_run1 / "silver_quarantine.parquet"
    q2 = quar_run2 / "silver_quarantine.parquet"
    if q1.exists() or q2.exists():
        assert q1.exists() and q2.exists()
        hq1 = hashlib.sha256(q1.read_bytes()).hexdigest()
        hq2 = hashlib.sha256(q2.read_bytes()).hexdigest()
        assert hq1 == hq2, f"Échec d'idempotence quarantaine bit-à-bit: {hq1} != {hq2}"


def test_idempotence_cli_silver_clean_identical_parquet_hash(tmp_path: Path) -> None:
    """Vérifie que deux exécutions CLI successives de silver clean produisent des fichiers bit-à-bit identiques."""
    from typer.testing import CliRunner

    from src.cli import app

    runner = CliRunner()
    cli_run1 = tmp_path / "cli_silver_run1"
    cli_run2 = tmp_path / "cli_silver_run2"
    cli_quar1 = tmp_path / "cli_quar_run1"
    cli_quar2 = tmp_path / "cli_quar_run2"

    res1 = runner.invoke(
        app,
        [
            "silver",
            "clean",
            "--bronze-dir",
            "data/degraded",
            "--silver-dir",
            str(cli_run1),
            "--quarantine-dir",
            str(cli_quar1),
        ],
    )
    assert res1.exit_code == 0, f"Erreur run1 CLI : {res1.output}"

    res2 = runner.invoke(
        app,
        [
            "silver",
            "clean",
            "--bronze-dir",
            "data/degraded",
            "--silver-dir",
            str(cli_run2),
            "--quarantine-dir",
            str(cli_quar2),
        ],
    )
    assert res2.exit_code == 0, f"Erreur run2 CLI : {res2.output}"

    expected_files = [
        "cleaning_audit_log.parquet",
        "patients.parquet",
        "encounters.parquet",
        "conditions.parquet",
        "observations.parquet",
        "prescriptions.parquet",
        "immunizations.parquet",
    ]
    for fname in expected_files:
        p1 = cli_run1 / fname
        p2 = cli_run2 / fname
        assert p1.exists(), f"Fichier CLI manquant run1: {fname}"
        assert p2.exists(), f"Fichier CLI manquant run2: {fname}"
        h1 = hashlib.sha256(p1.read_bytes()).hexdigest()
        h2 = hashlib.sha256(p2.read_bytes()).hexdigest()
        assert h1 == h2, f"Échec d'idempotence CLI bit-à-bit sur {fname}: {h1} != {h2}"

    q1 = cli_quar1 / "silver_quarantine.parquet"
    q2 = cli_quar2 / "silver_quarantine.parquet"
    if q1.exists() or q2.exists():
        assert q1.exists() and q2.exists()
        hq1 = hashlib.sha256(q1.read_bytes()).hexdigest()
        hq2 = hashlib.sha256(q2.read_bytes()).hexdigest()
        assert hq1 == hq2, f"Échec d'idempotence CLI quarantaine: {hq1} != {hq2}"


# ==============================================================================
# 13. Tier 2 : Cas Limites et Conditions aux Frontières (BVA & Edge Cases)
# ==============================================================================


def test_tier2_bva_leap_year_valid() -> None:
    """Vérifie la date bissextile valide '29/02/2024' -> '2024-02-29'."""
    res = normalize_date("29/02/2024")
    assert res.cleaned_value == "2024-02-29"


def test_tier2_bva_non_leap_year_quarantine() -> None:
    """Vérifie que '29/02/2023' (année non bissextile) est rejeté ou lève une erreur."""
    res = normalize_date("29/02/2023", raise_on_error=False)
    assert res.cleaned_value != "2023-02-29"


def test_tier2_bva_exact_pivot_boundary_25() -> None:
    """Pivot 25 : '15/08/25' -> '2025-08-15'."""
    res = normalize_date("15/08/25")
    assert res.cleaned_value == "2025-08-15"


def test_tier2_bva_exact_pivot_boundary_26() -> None:
    """Pivot 26 : '15/08/26' -> '1926-08-15'."""
    res = normalize_date("15/08/26")
    assert res.cleaned_value == "1926-08-15"


def test_tier2_bva_extreme_age_centenarian() -> None:
    """Âge centenaire : 'environ 105 ans' -> 2024 - 105 = 1919-07-01."""
    parsed = parse_approximate_age("environ 105 ans", ref_year=2024)
    assert parsed is not None
    assert parsed["birth_date"] == "1919-07-01"


def test_tier2_bva_extreme_age_infant() -> None:
    """Nourrisson : 'environ 0 ans' -> 2024-07-01."""
    parsed = parse_approximate_age("environ 0 ans", ref_year=2024)
    assert parsed is not None
    assert parsed["birth_date"] == "2024-07-01"


def test_tier2_bva_empty_string_graceful() -> None:
    """Tolérance aux chaînes vides sans crash."""
    res_date = normalize_date("")
    res_name = normalize_name("")
    res_sent = clean_sentinel("")
    assert res_date.cleaned_value in ("", None) or pd.isna(res_date.cleaned_value)
    assert res_name.cleaned_value == ""
    assert res_sent.cleaned_value in ("", None) or pd.isna(res_sent.cleaned_value)


def test_tier2_bva_whitespace_only_string() -> None:
    """Tolérance aux chaînes d'espaces blancs."""
    res_date = normalize_date("   ")
    assert res_date.cleaned_value in ("", "   ", None) or pd.isna(res_date.cleaned_value)


def test_tier2_bva_none_value_graceful() -> None:
    """Tolérance stricte aux valeurs None / NaN."""
    res_date = normalize_date(None)
    assert res_date.cleaned_value is None


def test_tier2_bva_unicode_nfd_normalization() -> None:
    """Vérifie la normalisation NFC sur des caractères décomposés NFD."""
    decomposed = unicodedata.normalize("NFD", "Tchagbélé")
    res = normalize_name(decomposed)
    assert unicodedata.is_normalized("NFC", res.cleaned_value)
    assert res.cleaned_value == "Tchagbélé"


# ==============================================================================
# 14. Tier 3 : Combinaisons Multi-Règles (Cross-Feature Combinations)
# ==============================================================================


def test_tier3_cross_patient_demographics() -> None:
    """Combine parsing de date + inversion de nom + mojibake + sentinelle dans une même ligne patient."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    engine = EngineCls()
    df_patient = pd.DataFrame(
        {
            "patient_id": ["P001"],
            "family_name": ["Dzifa HÃ´unkpatin"],
            "given_name": ["Dzifa"],
            "birth_date": ["15/05/1990"],
            "phone_number": ["ND"],
            "source_file": ["patients.parquet"],
            "source_row": [1],
            "ingested_at": ["2026-11-07T00:00:00Z"],
            "content_hash": ["h1"],
        }
    )

    cleaned_df, audit_recs, quar_recs = engine.clean_table("patients", df_patient)
    assert len(quar_recs) == 0
    row = cleaned_df.iloc[0]

    assert row["birth_date"] == "1990-05-15"
    assert "Hôunkpatin" in row["family_name"]
    assert row["phone_number"] is None or pd.isna(row["phone_number"])


def test_tier3_cross_observation_measurement() -> None:
    """Combine virgule décimale + normalisation unité non-UCUM + sentinelle dans une observation."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    engine = EngineCls()
    df_obs = pd.DataFrame(
        {
            "observation_id": ["OBS01"],
            "patient_id": ["P001"],
            "loinc_code": ["8310-5"],
            "value_string": ["38,5"],
            "value_unit": ["°C"],
            "source_file": ["observations.parquet"],
            "source_row": [1],
            "ingested_at": ["2026-11-07T00:00:00Z"],
            "content_hash": ["h1"],
        }
    )

    cleaned_df, audit_recs, _ = engine.clean_table("observations", df_obs)
    row = cleaned_df.iloc[0]
    assert float(row["value_string"]) == 38.5
    assert row["value_unit"] == "Cel"


def test_tier3_cross_encounter_facility_and_clinical_text() -> None:
    """Combine rapprochement formation sanitaire + libellé clinique + date dans encounter."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    engine = EngineCls()
    df_enc = pd.DataFrame(
        {
            "encounter_id": ["ENC01"],
            "patient_id": ["P001"],
            "facility_name": ["Centre Hôpital de District de Lomé Sud"],
            "reason_display": ["palu simple (forme libre)"],
            "start_date": ["12/08/2023"],
            "source_file": ["encounters.parquet"],
            "source_row": [1],
            "ingested_at": ["2026-11-07T00:00:00Z"],
            "content_hash": ["h1"],
        }
    )

    cleaned_df, audit_recs, _ = engine.clean_table("encounters", df_enc)
    row = cleaned_df.iloc[0]
    assert row["facility_name"] == "Hôpital de District de Lomé Sud"
    assert row["reason_display"] == "Paludisme"
    assert row["start_date"] == "2023-08-12"


# ==============================================================================
# 15. Tier 4 : Workloads Réalistes End-to-End
# ==============================================================================


def test_tier4_e2e_full_batch_run(tmp_path: Path) -> None:
    """Exécute un lot complet avec journalisation d'audit 100% et quarantaine sans interruption."""
    eng_mod = _require_engine_module()
    EngineCls = getattr(eng_mod, "CleaningEngine", None) or getattr(
        eng_mod, "SilverCleaningEngine", None
    )
    if not EngineCls:
        pytest.skip("CleaningEngine en attente d'implémentation")

    bronze_dir = tmp_path / "bronze"
    silver_dir = tmp_path / "silver"
    quarantine_dir = tmp_path / "quarantine"

    bronze_dir.mkdir(parents=True)

    df_p = pd.DataFrame(
        {
            "patient_id": ["P1", "P2"],
            "family_name": ["Dzifa Sanvee", "HÃ´unkpatin"],
            "given_name": ["Dzifa", "Koffi"],
            "birth_date": ["15/05/1990", "environ 10 ans"],
            "phone_number": ["ND", "999"],
            "source_file": ["patients.parquet", "patients.parquet"],
            "source_row": [1, 2],
            "ingested_at": ["2026-11-07T00:00:00Z", "2026-11-07T00:00:00Z"],
            "content_hash": ["h1", "h2"],
        }
    )
    df_p.to_parquet(bronze_dir / "patients.parquet")

    engine = EngineCls()
    summary = engine.clean_directory(
        bronze_dir=bronze_dir,
        silver_dir=silver_dir,
        quarantine_dir=quarantine_dir,
    )

    assert silver_dir.exists()
    assert (silver_dir / "patients.parquet").exists()
    assert (silver_dir / "cleaning_audit_log.parquet").exists() or (
        silver_dir / "cleaning_audit_log.jsonl"
    ).exists()

    df_cleaned = pd.read_parquet(silver_dir / "patients.parquet")
    assert len(df_cleaned) == 2
    assert summary.total_modifications > 0
