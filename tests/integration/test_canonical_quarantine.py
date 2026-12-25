"""Tests de validation opaque-box du moteur de quarantaine canonique (Étape 9).

Couvre :
- Spécification de QuarantineRecord (schéma Pydantic v2 et conformité Parquet)
- QuarantineManager / CanonicalQuarantineManager :
  * record_failure(...) non bloquant
  * get_records(...)
  * save(path) vers Parquet (et miroir JSONL)
  * Taxonomie standardisée des codes d'erreur (VAL_ERR_*)
- Invariants INV-06 (non-blocage du flux, conservation des données brutes)
- Tiers 1 (Feature Coverage >= 5) et Tier 2 (Boundary & Corner Cases >= 5)
"""

from __future__ import annotations

import json
import os
import uuid
from typing import TYPE_CHECKING, Any

import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

if TYPE_CHECKING:
    from pathlib import Path

IS_STRICT = os.environ.get("STRICT_E2E") == "1"


# ==============================================================================
# Helpers d'importation dynamique
# ==============================================================================


def _get_quarantine_module() -> Any:
    """Importe dynamiquement src.canonical_model.quarantine."""
    try:
        from src.canonical_model import quarantine

        return quarantine
    except ImportError:
        try:
            import src.canonical_model as cm

            if hasattr(cm, "QuarantineManager") or hasattr(cm, "CanonicalQuarantineManager"):
                return cm
        except ImportError:
            pass
        if IS_STRICT:
            pytest.fail("Module src.canonical_model.quarantine manquant")
        pytest.skip("src.canonical_model.quarantine en attente d'implémentation")


def _get_quarantine_record_cls() -> Any:
    """Récupère la classe QuarantineRecord."""
    mod = _get_quarantine_module()
    if hasattr(mod, "QuarantineRecord"):
        return mod.QuarantineRecord
    if IS_STRICT:
        pytest.fail("Classe QuarantineRecord manquante")
    pytest.skip("QuarantineRecord non disponible")


def _get_quarantine_manager_cls() -> Any:
    """Récupère QuarantineManager ou CanonicalQuarantineManager."""
    mod = _get_quarantine_module()
    for name in ["QuarantineManager", "CanonicalQuarantineManager", "QuarantineEngine"]:
        if hasattr(mod, name):
            return getattr(mod, name)
    if IS_STRICT:
        pytest.fail("Classe QuarantineManager manquante")
    pytest.skip("QuarantineManager non disponible")


# ==============================================================================
# TIER 1: FEATURE COVERAGE (>= 5 tests par composant)
# ==============================================================================


class TestQuarantineRecordSchema:
    """Tests du schéma QuarantineRecord (Tier 1 & Tier 2)."""

    def _valid_record_payload(self, **overrides: Any) -> dict[str, Any]:
        payload = {
            "quarantine_id": str(uuid.uuid4()),
            "source_file": "patients.parquet",
            "source_row": 15,
            "source_id": "002fafd8-2c2b-526a-a635-e8e443e7688d",
            "entity_type": "Patient",
            "error_code": "VAL_ERR_PYDANTIC",
            "error_message": "Validation failed: gender is invalid",
            "raw_data": json.dumps({"patient_id": "002f", "gender": "INVALID"}),
            "quarantined_at": "2026-11-07T14:15:00Z",
        }
        payload.update(overrides)
        return payload

    def test_quarantine_record_instantiation(self) -> None:
        """T1.1: Instanciation nominale d'un QuarantineRecord."""
        cls = _get_quarantine_record_cls()
        record = cls(**self._valid_record_payload())
        assert record.entity_type == "Patient"
        assert record.error_code == "VAL_ERR_PYDANTIC"
        assert "Validation failed" in record.error_message
        assert record.source_row == 15

    def test_quarantine_record_raw_data_retention(self) -> None:
        """T1.2: Conservation inviolable des données brutes en JSON string."""
        cls = _get_quarantine_record_cls()
        raw = json.dumps({"raw_field": "valeur_brute_conservée", "sentinel": 999})
        record = cls(**self._valid_record_payload(raw_data=raw))
        parsed = json.loads(record.raw_data)
        assert parsed["raw_field"] == "valeur_brute_conservée"
        assert parsed["sentinel"] == 999

    def test_quarantine_record_optional_source_row_and_id(self) -> None:
        """T1.3: source_row et source_id acceptent None si non identifiables."""
        cls = _get_quarantine_record_cls()
        record = cls(**self._valid_record_payload(source_row=None, source_id=None))
        assert record.source_row is None
        assert record.source_id is None

    def test_quarantine_record_all_entity_types(self) -> None:
        """T1.4: Accepte tous les types d'entités canoniques."""
        cls = _get_quarantine_record_cls()
        entities = [
            "Patient",
            "Structure",
            "Consultation",
            "Diagnostic",
            "Observation",
            "Medication",
            "Immunization",
            "Pregnancy",
            "AggregateIndicator",
        ]
        for ent in entities:
            record = cls(**self._valid_record_payload(entity_type=ent))
            assert record.entity_type == ent

    def test_quarantine_record_uuid_generation(self) -> None:
        """T1.5: Génération automatique ou acceptation d'un UUIDv4 valide."""
        cls = _get_quarantine_record_cls()
        uid = str(uuid.uuid4())
        record = cls(**self._valid_record_payload(quarantine_id=uid))
        assert record.quarantine_id == uid

    # TIER 2: Boundary & Corner Cases
    def test_quarantine_record_missing_required_entity_type(self) -> None:
        """T2.1: entity_type obligatoire manquant déclenche une erreur."""
        cls = _get_quarantine_record_cls()
        payload = self._valid_record_payload()
        payload.pop("entity_type")
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_quarantine_record_missing_error_code(self) -> None:
        """T2.2: error_code obligatoire manquant déclenche une erreur."""
        cls = _get_quarantine_record_cls()
        payload = self._valid_record_payload()
        payload.pop("error_code")
        with pytest.raises(ValidationError):
            cls(**payload)

    def test_quarantine_record_empty_raw_data_string(self) -> None:
        """T2.3: raw_data vide (chaîne vide ou '{}') manipulé sans crash."""
        cls = _get_quarantine_record_cls()
        record = cls(**self._valid_record_payload(raw_data="{}"))
        assert record.raw_data == "{}"

    def test_quarantine_record_long_error_message_resilience(self) -> None:
        """T2.4: Message d'erreur volumineux (ex: trace complète de validation) préservé."""
        cls = _get_quarantine_record_cls()
        long_msg = "Erreur de validation: " + "Détail x" * 500
        record = cls(**self._valid_record_payload(error_message=long_msg))
        assert len(record.error_message) > 4000

    def test_quarantine_record_special_characters_in_raw_data(self) -> None:
        """T2.5: raw_data contenant des caractères spéciaux Unicode, accents togolais et retours chariot."""
        cls = _get_quarantine_record_cls()
        complex_data = json.dumps(
            {
                "name": "Koffi-Éwé \n \t",
                "notes": 'Contient des guillemets "doubles" et des slashes /\\',
            }
        )
        record = cls(**self._valid_record_payload(raw_data=complex_data))
        assert "Koffi-Éwé" in record.raw_data


class TestQuarantineManager:
    """Tests pour QuarantineManager (Tier 1 & Tier 2)."""

    def test_manager_instantiation_and_empty_state(self) -> None:
        """T1.1: Instanciation et état initial vide."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        records = mgr.get_records()
        assert len(records) == 0

    def test_manager_record_failure_adds_item(self) -> None:
        """T1.2: Enregistrement d'un incident sans interruption (non-bloquant)."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        mgr.record_failure(
            entity_type="Patient",
            source_file="patients.parquet",
            source_row=10,
            source_id="TG-PAT-001",
            error_code="VAL_ERR_PYDANTIC",
            error_message="Invalid birth date format",
            raw_data=json.dumps({"birth_date": "invalid"}),
        )
        records = mgr.get_records()
        assert len(records) == 1
        assert records[0].error_code in ("VAL_ERR_PYDANTIC", "ERR_PYDANTIC_VALIDATION")

    def test_manager_record_multiple_failures(self) -> None:
        """T1.3: Enregistrement consécutif de plusieurs incidents d'entités variées."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        mgr.record_failure(
            entity_type="Patient",
            source_file="patients.parquet",
            source_row=1,
            source_id="PAT-1",
            error_code="VAL_ERR_MISSING_KEY",
            error_message="Missing NNI",
            raw_data="{}",
        )
        mgr.record_failure(
            entity_type="Consultation",
            source_file="encounters.parquet",
            source_row=2,
            source_id="ENC-1",
            error_code="VAL_ERR_RANGE",
            error_message="End date before start date",
            raw_data="{}",
        )
        mgr.record_failure(
            entity_type="Grossesse",
            source_file="conditions.parquet",
            source_row=3,
            source_id="COND-1",
            error_code="VAL_ERR_CLINICAL_CONSISTENCY",
            error_message="Biological sex male in pregnancy",
            raw_data="{}",
        )
        assert len(mgr.get_records()) == 3

    def test_manager_save_parquet_and_returns_count(self, tmp_path: Path) -> None:
        """T1.4: Persistance Parquet et retour du décompte d'enregistrements."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        mgr.record_failure(
            entity_type="Observation",
            source_file="observations.parquet",
            source_row=5,
            source_id="OBS-5",
            error_code="VAL_ERR_RANGE",
            error_message="Value out of range",
            raw_data="{}",
        )
        out_parquet = tmp_path / "test_quarantine.parquet"
        count = mgr.save(out_parquet)
        assert count == 1
        assert out_parquet.exists()

        # Lecture du fichier Parquet produit pour vérifier l'intégrité
        table = pq.read_table(out_parquet)
        assert table.num_rows == 1
        assert "entity_type" in table.column_names

    def test_manager_taxonomy_codes_recognition(self) -> None:
        """T1.5: Reconnaissance des codes d'erreur codifiés du référentiel technique."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        valid_codes = [
            "VAL_ERR_PYDANTIC",
            "VAL_ERR_MISSING_KEY",
            "VAL_ERR_EXTRA_FIELD",
            "VAL_ERR_INVALID_CODE",
            "VAL_ERR_TYPE_COERCION",
            "VAL_ERR_RANGE",
            "VAL_ERR_CLINICAL_CONSISTENCY",
            "VAL_ERR_GEOGRAPHY",
        ]
        for idx, code in enumerate(valid_codes):
            mgr.record_failure(
                entity_type="Diagnostic",
                source_file="conditions.parquet",
                source_row=idx,
                source_id=f"COND-{idx}",
                error_code=code,
                error_message=f"Test error code {code}",
                raw_data="{}",
            )
        assert len(mgr.get_records()) == len(valid_codes)

    # TIER 2: Boundary & Corner Cases
    def test_manager_save_empty_quarantine(self, tmp_path: Path) -> None:
        """T2.1: Enregistrement d'une quarantaine vide génère 0 ligne sans crash."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        out_parquet = tmp_path / "empty_quarantine.parquet"
        count = mgr.save(out_parquet)
        assert count == 0
        if out_parquet.exists():
            table = pq.read_table(out_parquet)
            assert table.num_rows == 0

    def test_manager_record_failure_with_none_values(self) -> None:
        """T2.2: Enregistrement avec source_row=None et source_id=None."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        mgr.record_failure(
            entity_type="Patient",
            source_file="patients.parquet",
            source_row=None,
            source_id=None,
            error_code="VAL_ERR_MISSING_KEY",
            error_message="Primary key missing from start",
            raw_data='{"corrupt": true}',
        )
        rec = mgr.get_records()[0]
        assert rec.source_row is None
        assert rec.source_id is None

    def test_manager_save_creates_parent_directory(self, tmp_path: Path) -> None:
        """T2.3: La méthode save() crée automatiquement les dossiers parents inexistants."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        mgr.record_failure(
            entity_type="Medication",
            source_file="prescriptions.parquet",
            source_row=1,
            source_id="PRES-1",
            error_code="VAL_ERR_RANGE",
            error_message="Quantity <= 0",
            raw_data="{}",
        )
        nested_path = tmp_path / "nested" / "subfolder" / "canonical_quarantine.parquet"
        count = mgr.save(nested_path)
        assert count == 1
        assert nested_path.exists()

    def test_manager_idempotent_save(self, tmp_path: Path) -> None:
        """T2.4: Sauvegarde répétée au même chemin écrase ou met à jour de façon déterministe."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        mgr.record_failure(
            entity_type="Vaccination",
            source_file="immunizations.parquet",
            source_row=1,
            source_id="IMM-1",
            error_code="VAL_ERR_RANGE",
            error_message="Dose > 5",
            raw_data="{}",
        )
        target = tmp_path / "idempotent.parquet"
        mgr.save(target)
        size1 = target.stat().st_size
        mgr.save(target)
        size2 = target.stat().st_size
        assert size1 == size2

    def test_manager_non_blocking_on_extreme_raw_data(self) -> None:
        """T2.5: Invariant INV-06 : Enregistrement de données extrêmement volumineuses sans crash."""
        mgr_cls = _get_quarantine_manager_cls()
        mgr = mgr_cls()
        massive_payload = json.dumps({"payload": "x" * 100_000})
        mgr.record_failure(
            entity_type="Observation",
            source_file="observations.parquet",
            source_row=999,
            source_id="OBS-EXTREME",
            error_code="VAL_ERR_TYPE_COERCION",
            error_message="Data massive payload",
            raw_data=massive_payload,
        )
        records = mgr.get_records()
        assert len(records) == 1
        assert len(records[0].raw_data) > 100_000
