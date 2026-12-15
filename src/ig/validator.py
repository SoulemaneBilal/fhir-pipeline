"""Moteur de validation des ressources FHIR R4 contre le Guide d'Implémentation Togo.

Valide des ressources JSON/dict unitaires, des fichiers sur disque, des lots de ressources,
les artefacts `StructureDefinition` compilés par SUSHI et les jeux de données « or »
(`data/canonical/` et `data/truth/`) contre les 9 profils nationaux togolais et leurs
invariants cliniques (`INV-02`, `inv-imm-dose`, UCUM, bornes GPS).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from fhir.resources.R4B import construct_fhir_element
from pydantic import ValidationError as PydanticV2ValidationError
from pydantic.v1.error_wrappers import ValidationError as PydanticV1ValidationError

from src.terminology.uris import (
    BASE_URI,
    URI_ATC,
    URI_CS_AGE_PRECISION,
    URI_CS_FACILITY_CATEGORY,
    URI_CS_PEV_VACCINES,
    URI_CS_PRIORITY_PATHOLOGY,
    URI_ENCOUNTER,
    URI_EXT_ESTIMATED_AGE,
    URI_FACILITY,
    URI_ICD10,
    URI_LOINC,
    URI_PATIENT_LOCAL,
    URI_PATIENT_MPI,
    URI_PATIENT_NNI,
    URI_PROFILE_CONDITION,
    URI_PROFILE_ENCOUNTER,
    URI_PROFILE_IMMUNIZATION,
    URI_PROFILE_LOCATION,
    URI_PROFILE_MEDICATION_REQUEST,
    URI_PROFILE_OBSERVATION,
    URI_PROFILE_ORGANIZATION,
    URI_PROFILE_PATIENT,
    URI_PROFILE_PROCEDURE,
    URI_SNOMED_CT,
    URI_UCUM,
)

logger = logging.getLogger(__name__)

FHIRValidationError = (PydanticV1ValidationError, PydanticV2ValidationError)

DEFAULT_PROFILES_DIR: Path = Path("ig/fsh-generated/resources")
URI_EXT_CONSENT_MODE: str = f"{BASE_URI}/StructureDefinition/consent-mode"

VALID_GENDERS: frozenset[str] = frozenset({"male", "female", "other", "unknown"})
VALID_AGE_PRECISIONS: frozenset[str] = frozenset({"EXACT", "YEAR_ONLY", "ESTIMATED"})
VALID_CONSENT_MODES: frozenset[str] = frozenset({"OPT_IN", "OPT_OUT", "EMERGENCY_OVERRIDE"})
VALID_FACILITY_CATEGORIES: frozenset[str] = frozenset({"CHU", "CHR", "Hospital", "CMS", "USP"})

OBSTETRICAL_SNOMED_CODES: frozenset[str] = frozenset({"11466000", "236973005"})
OBSTETRICAL_ICD10_PREFIXES: tuple[str, ...] = ("O80", "O82", "O66", "Z34")

PROFILE_NAME_TO_URI: dict[str, str] = {
    "TogoPatient": URI_PROFILE_PATIENT,
    "TogoEncounter": URI_PROFILE_ENCOUNTER,
    "TogoCondition": URI_PROFILE_CONDITION,
    "TogoObservation": URI_PROFILE_OBSERVATION,
    "TogoProcedure": URI_PROFILE_PROCEDURE,
    "TogoMedicationRequest": URI_PROFILE_MEDICATION_REQUEST,
    "TogoImmunization": URI_PROFILE_IMMUNIZATION,
    "TogoLocation": URI_PROFILE_LOCATION,
    "TogoOrganization": URI_PROFILE_ORGANIZATION,
}

RESOURCE_TYPE_TO_PROFILE_URI: dict[str, str] = {
    "Patient": URI_PROFILE_PATIENT,
    "Encounter": URI_PROFILE_ENCOUNTER,
    "Condition": URI_PROFILE_CONDITION,
    "Observation": URI_PROFILE_OBSERVATION,
    "Procedure": URI_PROFILE_PROCEDURE,
    "MedicationRequest": URI_PROFILE_MEDICATION_REQUEST,
    "Immunization": URI_PROFILE_IMMUNIZATION,
    "Location": URI_PROFILE_LOCATION,
    "Organization": URI_PROFILE_ORGANIZATION,
}

URI_TO_PROFILE_NAME: dict[str, str] = {uri: name for name, uri in PROFILE_NAME_TO_URI.items()}

PATHOLOGY_GROUP_TO_CODE: dict[str, str] = {
    "malaria": "MALARIA",
    "paludisme": "MALARIA",
    "ari": "ARI",
    "ira": "ARI",
    "respiratory": "ARI",
    "diarrhea": "DIARRHEA",
    "diarrhee": "DIARRHEA",
    "hiv": "HIV",
    "vih": "HIV",
    "tb": "TB",
    "tuberculosis": "TB",
    "tuberculose": "TB",
    "hta": "HTA",
    "hypertension": "HTA",
    "diabetes": "DIABETES",
    "diabete": "DIABETES",
    "smi": "SMI",
    "maternal": "SMI",
    "malnutrition": "MALNUTRITION",
}

ENCOUNTER_CLASS_TO_ACTCODE: dict[str, tuple[str, str]] = {
    "ambulatory": ("AMB", "Ambulatoire"),
    "amb": ("AMB", "Ambulatoire"),
    "inpatient": ("IMP", "Hospitalisation"),
    "imp": ("IMP", "Hospitalisation"),
    "emergency": ("EMER", "Urgence"),
    "emer": ("EMER", "Urgence"),
}


@dataclass
class ValidationErrorDetail:
    """Détail structuré d'une erreur ou violation de règle de conformité FHIR."""

    severity: str
    path: str
    message: str
    rule_id: str | None = None


@dataclass
class ValidationReport:
    """Rapport de validation d'une ressource FHIR individuelle."""

    is_valid: bool
    profile_url: str
    errors: list[ValidationErrorDetail] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    resource_type: str | None = None
    resource_id: str | None = None


@dataclass
class DatasetValidationSummary:
    """Synthèse statistique de validation sur un lot de ressources FHIR."""

    total_count: int
    valid_count: int
    invalid_count: int
    profile_url: str | None = None
    reports: list[ValidationReport] = field(default_factory=list)
    error_counts_by_rule: dict[str, int] = field(default_factory=dict)

    @property
    def conformance_rate(self) -> float:
        """Pourcentage de ressources valides dans le lot."""
        if self.total_count == 0:
            return 100.0
        return round((self.valid_count / self.total_count) * 100.0, 2)


def _format_iso_date(value: Any) -> str | None:
    """Convertit une date/datetime Python ou chaîne en date ISO `YYYY-MM-DD`."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else (text or None)


def _format_iso_datetime(value: Any) -> str | None:
    """Convertit un datetime/date Python ou chaîne en datetime ISO 8601 avec fuseau UTC."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=dt.UTC).isoformat().replace("+00:00", "Z")
        return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, dt.date):
        return f"{value.isoformat()}T00:00:00Z"
    text = str(value).strip()
    if not text:
        return None
    if "T" not in text and len(text) == 10:
        return f"{text}T00:00:00Z"
    return text


def _normalize_profile_filter(profile_filter: str) -> set[str]:
    """Résout un filtre CLI (`all`, `TogoPatient`, liste séparée par virgules) en noms de profils."""
    raw = profile_filter.strip()
    if not raw or raw.lower() == "all":
        return set(PROFILE_NAME_TO_URI.keys())

    requested: set[str] = set()
    by_lower = {name.lower(): name for name in PROFILE_NAME_TO_URI}
    by_id = {uri.rsplit("/", 1)[-1].lower(): name for name, uri in PROFILE_NAME_TO_URI.items()}

    for token in raw.split(","):
        cleaned = token.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if low in by_lower:
            requested.add(by_lower[low])
        elif low in by_id:
            requested.add(by_id[low])
        elif cleaned in URI_TO_PROFILE_NAME:
            requested.add(URI_TO_PROFILE_NAME[cleaned])
        else:
            raise ValueError(
                f"Profil Togo inconnu : '{cleaned}'. "
                f"Valeurs valides : all, {', '.join(sorted(PROFILE_NAME_TO_URI))}"
            )
    return requested


class ResourceValidator:
    """Validateur de conformité FHIR R4 contre les profils nationaux du Guide Togo."""

    def __init__(self, profiles_dir: Path = DEFAULT_PROFILES_DIR) -> None:
        """Initialise le validateur et charge les artefacts JSON disponibles.

        Args:
            profiles_dir: Répertoire contenant les `StructureDefinition-*.json`,
                `CodeSystem-*.json` et `ValueSet-*.json` compilés par SUSHI.
        """
        self.profiles_dir: Path = Path(profiles_dir)
        self.profiles: dict[str, dict[str, Any]] = {}
        self.codesystems: dict[str, dict[str, Any]] = {}
        self.valuesets: dict[str, dict[str, Any]] = {}
        self._load_ig_artifacts()

    def _load_ig_artifacts(self) -> None:
        """Charge les définitions compilées depuis `self.profiles_dir` si disponibles."""
        if not self.profiles_dir.exists():
            return
        for json_path in sorted(self.profiles_dir.glob("*.json")):
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Impossible de charger l'artefact IG %s : %s", json_path, exc)
                continue
            if not isinstance(data, dict):
                continue
            url = data.get("url")
            res_type = data.get("resourceType")
            if not isinstance(url, str):
                continue
            if res_type == "StructureDefinition":
                self.profiles[url] = data
            elif res_type == "CodeSystem":
                self.codesystems[url] = data
            elif res_type == "ValueSet":
                self.valuesets[url] = data

    def _resolve_profile_url(
        self,
        resource_dict: dict[str, Any],
        profile_url: str | None,
    ) -> str:
        """Détermine l'URI canonique de profil applicable à la ressource."""
        if profile_url:
            return profile_url
        meta = resource_dict.get("meta")
        if isinstance(meta, dict):
            declared_profiles = meta.get("profile")
            if isinstance(declared_profiles, list) and declared_profiles:
                first = declared_profiles[0]
                if isinstance(first, str):
                    return first
        resource_type = resource_dict.get("resourceType")
        if isinstance(resource_type, str) and resource_type in RESOURCE_TYPE_TO_PROFILE_URI:
            return RESOURCE_TYPE_TO_PROFILE_URI[resource_type]
        return ""

    def _resolve_patient_gender(
        self,
        resource_dict: dict[str, Any],
        context_patients: dict[str, dict[str, Any]] | None,
    ) -> str | None:
        """Résout le sexe biologique du patient référencé par `subject` si disponible."""
        subject = resource_dict.get("subject")
        if not isinstance(subject, dict):
            return None
        ref = subject.get("reference")
        if not isinstance(ref, str) or not ref:
            return None

        if context_patients:
            candidate = context_patients.get(ref)
            if candidate is None and "/" in ref:
                candidate = context_patients.get(ref.split("/", 1)[1])
            if isinstance(candidate, dict):
                gender = candidate.get("gender")
                if isinstance(gender, str):
                    return gender

        contained = resource_dict.get("contained")
        if isinstance(contained, list) and ref.startswith("#"):
            target_id = ref[1:]
            for item in contained:
                if (
                    isinstance(item, dict)
                    and item.get("resourceType") == "Patient"
                    and item.get("id") == target_id
                ):
                    gender = item.get("gender")
                    if isinstance(gender, str):
                        return gender
        return None

    def _check_togo_patient(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
        warnings: list[str],
    ) -> None:
        """Vérifie les contraintes du profil TogoPatient."""
        gender = resource.get("gender")
        if not gender:
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Patient.gender",
                    message="Le champ Patient.gender (1..1) est obligatoire dans TogoPatient.",
                    rule_id="TOGO-PAT-GENDER",
                )
            )
        elif gender not in VALID_GENDERS:
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Patient.gender",
                    message=f"Code genre administratif invalide : '{gender}'.",
                    rule_id="TOGO-PAT-GENDER-VALUE",
                )
            )

        identifiers = resource.get("identifier")
        if isinstance(identifiers, list):
            for idx, ident in enumerate(identifiers):
                if not isinstance(ident, dict):
                    continue
                sys_uri = ident.get("system")
                if sys_uri in (
                    URI_PATIENT_MPI,
                    URI_PATIENT_LOCAL,
                    URI_PATIENT_NNI,
                ) and not ident.get("value"):
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path=f"Patient.identifier[{idx}].value",
                            message=f"Valeur d'identifiant obligatoire pour le système {sys_uri}.",
                            rule_id="TOGO-PAT-IDENT-VALUE",
                        )
                    )

        all_extensions: list[dict[str, Any]] = []
        if isinstance(resource.get("extension"), list):
            all_extensions.extend(e for e in resource["extension"] if isinstance(e, dict))
        birth_ext = resource.get("_birthDate")
        if isinstance(birth_ext, dict) and isinstance(birth_ext.get("extension"), list):
            all_extensions.extend(e for e in birth_ext["extension"] if isinstance(e, dict))

        for ext in all_extensions:
            url = ext.get("url")
            if url == URI_EXT_ESTIMATED_AGE:
                val_cc = ext.get("valueCodeableConcept", {})
                codings = val_cc.get("coding", []) if isinstance(val_cc, dict) else []
                for coding in codings:
                    code = coding.get("code") if isinstance(coding, dict) else None
                    if code and code not in VALID_AGE_PRECISIONS:
                        errors.append(
                            ValidationErrorDetail(
                                severity="error",
                                path="Patient.extension[estimated-age-precision]",
                                message=f"Code de précision d'âge invalide : '{code}'.",
                                rule_id="TOGO-EXT-AGE-PRECISION",
                            )
                        )
            elif url == URI_EXT_CONSENT_MODE:
                val_code = ext.get("valueCode")
                if val_code and val_code not in VALID_CONSENT_MODES:
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path="Patient.extension[consent-mode]",
                            message=f"Code de modalité de consentement invalide : '{val_code}'.",
                            rule_id="TOGO-EXT-CONSENT",
                        )
                    )

        if not resource.get("identifier"):
            warnings.append("TogoPatient sans identifiant déclaré (MPI/IPP/NNI recommandé).")

    def _check_togo_encounter(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
    ) -> None:
        """Vérifie les contraintes du profil TogoEncounter."""
        if not resource.get("subject"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Encounter.subject",
                    message="Le champ Encounter.subject (1..1) est obligatoire dans TogoEncounter.",
                    rule_id="TOGO-ENC-SUBJECT",
                )
            )
        period = resource.get("period")
        if isinstance(period, dict):
            start = period.get("start")
            end = period.get("end")
            if isinstance(start, str) and isinstance(end, str) and start > end:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Encounter.period",
                        message=f"Inversion chronologique détectée : start ({start}) > end ({end}).",
                        rule_id="TOGO-ENC-CHRONO",
                    )
                )

    def _check_togo_condition(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
        context_patients: dict[str, dict[str, Any]] | None,
    ) -> None:
        """Vérifie les contraintes du profil TogoCondition et l'invariant INV-02."""
        if not resource.get("clinicalStatus"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Condition.clinicalStatus",
                    message="Condition.clinicalStatus (1..1) est obligatoire dans TogoCondition.",
                    rule_id="TOGO-COND-CLINICAL-STATUS",
                )
            )
        if not resource.get("code"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Condition.code",
                    message="Condition.code (1..1) est obligatoire dans TogoCondition.",
                    rule_id="TOGO-COND-CODE",
                )
            )

        patient_gender = self._resolve_patient_gender(resource, context_patients)
        if patient_gender == "male":
            codings = (
                resource.get("code", {}).get("coding", [])
                if isinstance(resource.get("code"), dict)
                else []
            )
            is_maternal = any(
                isinstance(c, dict)
                and (
                    (c.get("system") == URI_CS_PRIORITY_PATHOLOGY and c.get("code") == "SMI")
                    or (
                        c.get("system") == URI_ICD10
                        and isinstance(c.get("code"), str)
                        and c["code"].startswith(OBSTETRICAL_ICD10_PREFIXES)
                    )
                )
                for c in codings
            )
            if is_maternal:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Condition.code",
                        message="Violation INV-02 : diagnostic obstétrical/grossesse sur un patient masculin.",
                        rule_id="TOGO-INV-02",
                    )
                )

    def _check_togo_observation(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
    ) -> None:
        """Vérifie les contraintes du profil TogoObservation (notamment UCUM obligatoire)."""
        if not resource.get("subject"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Observation.subject",
                    message="Observation.subject (1..1) est obligatoire dans TogoObservation.",
                    rule_id="TOGO-OBS-SUBJECT",
                )
            )
        vq = resource.get("valueQuantity")
        if isinstance(vq, dict):
            if vq.get("value") is None:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Observation.valueQuantity.value",
                        message="valueQuantity.value (1..1) est obligatoire dans TogoObservation.",
                        rule_id="TOGO-OBS-QTY-VALUE",
                    )
                )
            if not vq.get("unit"):
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Observation.valueQuantity.unit",
                        message="valueQuantity.unit (1..1) est obligatoire dans TogoObservation.",
                        rule_id="TOGO-OBS-QTY-UNIT",
                    )
                )
            if vq.get("system") != URI_UCUM:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Observation.valueQuantity.system",
                        message=f"valueQuantity.system doit être strictement '{URI_UCUM}'.",
                        rule_id="TOGO-OBS-UCUM-SYSTEM",
                    )
                )
            if not vq.get("code"):
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Observation.valueQuantity.code",
                        message="valueQuantity.code UCUM (1..1) est obligatoire dans TogoObservation.",
                        rule_id="TOGO-OBS-UCUM-CODE",
                    )
                )

        components = resource.get("component")
        if isinstance(components, list):
            for idx, comp in enumerate(components):
                if not isinstance(comp, dict):
                    continue
                comp_vq = comp.get("valueQuantity")
                if isinstance(comp_vq, dict):
                    if comp_vq.get("system") != URI_UCUM:
                        errors.append(
                            ValidationErrorDetail(
                                severity="error",
                                path=f"Observation.component[{idx}].valueQuantity.system",
                                message=f"component.valueQuantity.system doit être strictement '{URI_UCUM}'.",
                                rule_id="TOGO-OBS-UCUM-SYSTEM",
                            )
                        )
                    if not comp_vq.get("code") or not comp_vq.get("unit"):
                        errors.append(
                            ValidationErrorDetail(
                                severity="error",
                                path=f"Observation.component[{idx}].valueQuantity",
                                message="component.valueQuantity.unit et code UCUM obligatoires.",
                                rule_id="TOGO-OBS-UCUM-CODE",
                            )
                        )

    def _check_togo_procedure(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
        context_patients: dict[str, dict[str, Any]] | None,
    ) -> None:
        """Vérifie les contraintes du profil TogoProcedure et l'invariant inv-02."""
        if not resource.get("code"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Procedure.code",
                    message="Procedure.code (1..1) est obligatoire dans TogoProcedure.",
                    rule_id="TOGO-PROC-CODE",
                )
            )

        patient_gender = self._resolve_patient_gender(resource, context_patients)
        if patient_gender == "male":
            codings = (
                resource.get("code", {}).get("coding", [])
                if isinstance(resource.get("code"), dict)
                else []
            )
            is_obstetrical = any(
                isinstance(c, dict)
                and (
                    (c.get("system") == URI_SNOMED_CT and c.get("code") in OBSTETRICAL_SNOMED_CODES)
                    or (
                        c.get("system") == URI_ICD10
                        and isinstance(c.get("code"), str)
                        and c["code"].startswith(("O80", "O82"))
                    )
                )
                for c in codings
            )
            if is_obstetrical:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Procedure.code",
                        message="Violation INV-02 : acte obstétrical (césarienne/accouchement) interdit chez un patient masculin.",
                        rule_id="TOGO-INV-02",
                    )
                )

    def _check_togo_medication_request(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
    ) -> None:
        """Vérifie les contraintes du profil TogoMedicationRequest."""
        if not resource.get("medicationCodeableConcept") and not resource.get(
            "medicationReference"
        ):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="MedicationRequest.medication[x]",
                    message="MedicationRequest.medication[x] (1..1) est obligatoire.",
                    rule_id="TOGO-MED-MEDICATION",
                )
            )

    def _check_togo_immunization(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
    ) -> None:
        """Vérifie les contraintes du profil TogoImmunization et l'invariant inv-imm-dose."""
        if not resource.get("occurrenceDateTime"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Immunization.occurrenceDateTime",
                    message="Immunization.occurrenceDateTime (1..1) est obligatoire dans TogoImmunization.",
                    rule_id="TOGO-IMM-OCCURRENCE",
                )
            )
        protocols = resource.get("protocolApplied")
        if isinstance(protocols, list):
            for idx, proto in enumerate(protocols):
                if not isinstance(proto, dict):
                    continue
                dose = proto.get("doseNumberPositiveInt")
                if dose is None:
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path=f"Immunization.protocolApplied[{idx}].doseNumberPositiveInt",
                            message="doseNumberPositiveInt (1..1) est obligatoire dans protocolApplied.",
                            rule_id="TOGO-IMM-DOSE-REQ",
                        )
                    )
                elif not isinstance(dose, int) or dose < 1 or dose > 5:
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path=f"Immunization.protocolApplied[{idx}].doseNumberPositiveInt",
                            message=f"Violation inv-imm-dose : numéro de dose ({dose}) hors intervalle [1..5].",
                            rule_id="TOGO-INV-IMM-DOSE",
                        )
                    )

    def _check_togo_location(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
    ) -> None:
        """Vérifie les contraintes du profil TogoLocation (nom, GPS, catégorie FOSA)."""
        if not resource.get("name"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Location.name",
                    message="Location.name (1..1) est obligatoire dans TogoLocation.",
                    rule_id="TOGO-LOC-NAME",
                )
            )
        position = resource.get("position")
        if isinstance(position, dict):
            lat = position.get("latitude")
            lon = position.get("longitude")
            if lat is not None and not (-90.0 <= float(lat) <= 90.0):
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Location.position.latitude",
                        message=f"Latitude GPS hors bornes [-90, 90] : {lat}.",
                        rule_id="TOGO-LOC-GPS-LAT",
                    )
                )
            if lon is not None and not (-180.0 <= float(lon) <= 180.0):
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="Location.position.longitude",
                        message=f"Longitude GPS hors bornes [-180, 180] : {lon}.",
                        rule_id="TOGO-LOC-GPS-LON",
                    )
                )
        loc_types = resource.get("type")
        if isinstance(loc_types, list):
            for idx, loc_type in enumerate(loc_types):
                if not isinstance(loc_type, dict):
                    continue
                for coding in loc_type.get("coding", []):
                    if (
                        isinstance(coding, dict)
                        and coding.get("system") == URI_CS_FACILITY_CATEGORY
                        and coding.get("code") not in VALID_FACILITY_CATEGORIES
                    ):
                        errors.append(
                            ValidationErrorDetail(
                                severity="error",
                                path=f"Location.type[{idx}].coding",
                                message=f"Catégorie FOSA inconnue : '{coding.get('code')}'.",
                                rule_id="TOGO-LOC-CATEGORY",
                            )
                        )

    def _check_togo_organization(
        self,
        resource: dict[str, Any],
        errors: list[ValidationErrorDetail],
    ) -> None:
        """Vérifie les contraintes du profil TogoOrganization."""
        if not resource.get("name"):
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="Organization.name",
                    message="Organization.name (1..1) est obligatoire dans TogoOrganization.",
                    rule_id="TOGO-ORG-NAME",
                )
            )

    def validate_resource(
        self,
        resource_dict: dict[str, Any],
        profile_url: str | None = None,
        context_patients: dict[str, dict[str, Any]] | None = None,
    ) -> ValidationReport:
        """Valide un dictionnaire représentant une ressource FHIR R4 contre un profil Togo.

        Args:
            resource_dict: Dictionnaire JSON de la ressource FHIR.
            profile_url: URI canonique explicite du profil cible (optionnel).
            context_patients: Index optionnel `{ref_or_id: patient_dict}` pour les invariants
                inter-ressources (ex: `INV-02` sur `Procedure` / `Condition`).

        Returns:
            Instance de `ValidationReport`.
        """
        errors: list[ValidationErrorDetail] = []
        warnings: list[str] = []

        if not isinstance(resource_dict, dict):
            return ValidationReport(
                is_valid=False,
                profile_url=profile_url or "",
                errors=[
                    ValidationErrorDetail(
                        severity="error",
                        path="$",
                        message="La ressource doit être un dictionnaire JSON.",
                        rule_id="FHIR-R4-TYPE",
                    )
                ],
            )

        resource_type = resource_dict.get("resourceType")
        resource_id = resource_dict.get("id")
        resolved_profile = self._resolve_profile_url(resource_dict, profile_url)

        if not isinstance(resource_type, str) or not resource_type:
            return ValidationReport(
                is_valid=False,
                profile_url=resolved_profile,
                errors=[
                    ValidationErrorDetail(
                        severity="error",
                        path="resourceType",
                        message="Champ obligatoire 'resourceType' manquant ou invalide.",
                        rule_id="FHIR-R4-RESOURCETYPE",
                    )
                ],
                resource_type=None,
                resource_id=str(resource_id) if resource_id is not None else None,
            )

        # 1. Validation structurelle FHIR R4 via fhir.resources
        try:
            construct_fhir_element(resource_type, resource_dict)
        except FHIRValidationError as exc:
            for err in exc.errors():
                loc = ".".join(str(part) for part in err.get("loc", ()))
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path=f"{resource_type}.{loc}" if loc else resource_type,
                        message=str(err.get("msg", "Erreur de validation FHIR R4")),
                        rule_id="FHIR-R4-STRUCT",
                    )
                )
        except (KeyError, LookupError, TypeError, ValueError) as exc:
            errors.append(
                ValidationErrorDetail(
                    severity="error",
                    path="resourceType",
                    message=f"Ressource FHIR R4 non reconnue ou invalide ({resource_type}) : {exc}",
                    rule_id="FHIR-R4-UNKNOWN",
                )
            )

        # 2. Cohérence avec le StructureDefinition compilé s'il est chargé
        if resolved_profile and resolved_profile in self.profiles:
            expected_type = self.profiles[resolved_profile].get("type")
            if expected_type and expected_type != resource_type:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path="resourceType",
                        message=(
                            f"Incohérence de type : le profil {resolved_profile} attend "
                            f"'{expected_type}', reçu '{resource_type}'."
                        ),
                        rule_id="TOGO-PROFILE-TYPE",
                    )
                )

        # 3. Validation des règles normatives des 9 profils Togo
        if resolved_profile == URI_PROFILE_PATIENT:
            self._check_togo_patient(resource_dict, errors, warnings)
        elif resolved_profile == URI_PROFILE_ENCOUNTER:
            self._check_togo_encounter(resource_dict, errors)
        elif resolved_profile == URI_PROFILE_CONDITION:
            self._check_togo_condition(resource_dict, errors, context_patients)
        elif resolved_profile == URI_PROFILE_OBSERVATION:
            self._check_togo_observation(resource_dict, errors)
        elif resolved_profile == URI_PROFILE_PROCEDURE:
            self._check_togo_procedure(resource_dict, errors, context_patients)
        elif resolved_profile == URI_PROFILE_MEDICATION_REQUEST:
            self._check_togo_medication_request(resource_dict, errors)
        elif resolved_profile == URI_PROFILE_IMMUNIZATION:
            self._check_togo_immunization(resource_dict, errors)
        elif resolved_profile == URI_PROFILE_LOCATION:
            self._check_togo_location(resource_dict, errors)
        elif resolved_profile == URI_PROFILE_ORGANIZATION:
            self._check_togo_organization(resource_dict, errors)

        return ValidationReport(
            is_valid=len(errors) == 0,
            profile_url=resolved_profile,
            errors=errors,
            warnings=warnings,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
        )

    def validate_file(
        self,
        file_path: Path,
        profile_url: str | None = None,
    ) -> ValidationReport:
        """Charge un fichier JSON FHIR depuis le disque et retourne son rapport de validation.

        Args:
            file_path: Chemin vers le fichier JSON FHIR.
            profile_url: URI canonique optionnelle du profil cible.

        Returns:
            Instance de `ValidationReport`.
        """
        path = Path(file_path)
        if not path.exists():
            return ValidationReport(
                is_valid=False,
                profile_url=profile_url or "",
                errors=[
                    ValidationErrorDetail(
                        severity="error",
                        path=str(path),
                        message=f"Fichier FHIR introuvable : {path}",
                        rule_id="IO-FILE-NOT-FOUND",
                    )
                ],
            )
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return ValidationReport(
                is_valid=False,
                profile_url=profile_url or "",
                errors=[
                    ValidationErrorDetail(
                        severity="error",
                        path=str(path),
                        message=f"Impossible de parser le JSON FHIR : {exc}",
                        rule_id="IO-JSON-INVALID",
                    )
                ],
            )
        return self.validate_resource(payload, profile_url=profile_url)

    def validate_dataset(
        self,
        resources: list[dict[str, Any]],
        profile_url: str | None = None,
        context_patients: dict[str, dict[str, Any]] | None = None,
    ) -> DatasetValidationSummary:
        """Valide un lot de ressources FHIR et agrège les statistiques de conformité.

        Indexe automatiquement les ressources `Patient` présentes dans `resources` pour
        permettre les vérifications inter-ressources (ex: `INV-02`).

        Args:
            resources: Liste de dictionnaires FHIR.
            profile_url: URI canonique optionnelle appliquée à toutes les ressources du lot.
            context_patients: Index patient externe optionnel fusionné avec ceux du lot.

        Returns:
            Instance de `DatasetValidationSummary`.
        """
        patient_index: dict[str, dict[str, Any]] = dict(context_patients or {})
        for res in resources:
            if isinstance(res, dict) and res.get("resourceType") == "Patient":
                pat_id = res.get("id")
                if isinstance(pat_id, str) and pat_id:
                    patient_index[pat_id] = res
                    patient_index[f"Patient/{pat_id}"] = res

        reports: list[ValidationReport] = []
        valid_count = 0
        invalid_count = 0
        error_counts_by_rule: dict[str, int] = {}

        for res in resources:
            report = self.validate_resource(
                res,
                profile_url=profile_url,
                context_patients=patient_index if patient_index else None,
            )
            reports.append(report)
            if report.is_valid:
                valid_count += 1
            else:
                invalid_count += 1
                for err in report.errors:
                    key = err.rule_id or "UNKNOWN"
                    error_counts_by_rule[key] = error_counts_by_rule.get(key, 0) + 1

        return DatasetValidationSummary(
            total_count=len(resources),
            valid_count=valid_count,
            invalid_count=invalid_count,
            profile_url=profile_url,
            reports=reports,
            error_counts_by_rule=error_counts_by_rule,
        )

    def validate_profiles_artifacts(
        self,
        profile_filter: str = "all",
    ) -> DatasetValidationSummary:
        """Vérifie la présence et l'intégrité des `StructureDefinition` compilées du Guide Togo.

        Args:
            profile_filter: `"all"` ou noms de profils séparés par des virgules (`TogoPatient`, ...).

        Returns:
            `DatasetValidationSummary` portant sur les `StructureDefinition` sélectionnées.
        """
        selected_names = sorted(_normalize_profile_filter(profile_filter))
        reports: list[ValidationReport] = []
        valid_count = 0
        invalid_count = 0
        error_counts_by_rule: dict[str, int] = {}

        for name in selected_names:
            uri = PROFILE_NAME_TO_URI[name]
            sd = self.profiles.get(uri)
            errors: list[ValidationErrorDetail] = []

            if sd is None:
                errors.append(
                    ValidationErrorDetail(
                        severity="error",
                        path=str(self.profiles_dir),
                        message=f"StructureDefinition introuvable pour {name} ({uri}).",
                        rule_id="IG-PROFILE-MISSING",
                    )
                )
            else:
                if sd.get("fhirVersion") != "4.0.1":
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path="StructureDefinition.fhirVersion",
                            message=f"Version FHIR attendue '4.0.1', trouvée '{sd.get('fhirVersion')}'.",
                            rule_id="IG-PROFILE-FHIR-VERSION",
                        )
                    )
                if sd.get("status") != "active":
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path="StructureDefinition.status",
                            message=f"Statut attendu 'active', trouvé '{sd.get('status')}'.",
                            rule_id="IG-PROFILE-STATUS",
                        )
                    )
                differential = sd.get("differential", {})
                snapshot = sd.get("snapshot", {})
                has_elements = (
                    isinstance(differential, dict) and bool(differential.get("element"))
                ) or (isinstance(snapshot, dict) and bool(snapshot.get("element")))
                if not has_elements:
                    errors.append(
                        ValidationErrorDetail(
                            severity="error",
                            path="StructureDefinition.differential",
                            message=f"Aucun élément (differential/snapshot) défini pour {name}.",
                            rule_id="IG-PROFILE-ELEMENTS",
                        )
                    )

            report = ValidationReport(
                is_valid=len(errors) == 0,
                profile_url=uri,
                errors=errors,
                resource_type="StructureDefinition",
                resource_id=name,
            )
            reports.append(report)
            if report.is_valid:
                valid_count += 1
            else:
                invalid_count += 1
                for err in errors:
                    key = err.rule_id or "UNKNOWN"
                    error_counts_by_rule[key] = error_counts_by_rule.get(key, 0) + 1

        return DatasetValidationSummary(
            total_count=len(selected_names),
            valid_count=valid_count,
            invalid_count=invalid_count,
            profile_url=None,
            reports=reports,
            error_counts_by_rule=error_counts_by_rule,
        )

    def validate_gold_parquet_dataset(
        self,
        dataset_dir: Path,
        dataset_type: str = "canonical",
        profile_filter: str = "all",
        sample_limit: int | None = 100,
    ) -> dict[str, DatasetValidationSummary]:
        """Projette et valide les données « or » (`canonical` ou `truth`) contre les profils Togo.

        Args:
            dataset_dir: Répertoire contenant les tables Parquet (`data/canonical` ou `data/truth`).
            dataset_type: Type de jeu de données (`"canonical"` ou `"truth"`).
            profile_filter: Filtre de profils (`"all"` ou nom(s) de profils Togo).
            sample_limit: Nombre maximal de lignes validées par table (`None` ou `0` = 100 % des lignes).

        Returns:
            Dictionnaire `{nom_profil: DatasetValidationSummary}` pour chaque profil évalué.
        """
        base_dir = Path(dataset_dir)
        selected_profiles = _normalize_profile_filter(profile_filter)
        limit = None if (sample_limit is None or sample_limit <= 0) else sample_limit

        def _read_rows(filename: str) -> list[dict[str, Any]]:
            path = base_dir / filename
            if not path.exists():
                return []
            table = pq.read_table(path)
            if limit is not None:
                table = table.slice(0, limit)
            return table.to_pylist()

        # Index complet des patients pour le contrôle croisé INV-02
        patient_context: dict[str, dict[str, Any]] = {}
        patients_path = base_dir / "patients.parquet"
        if patients_path.exists():
            pat_table = pq.read_table(patients_path, columns=["patient_id", "gender"])
            for row in pat_table.to_pylist():
                pid = row.get("patient_id")
                gender = row.get("gender")
                if pid and gender:
                    entry = {"resourceType": "Patient", "id": str(pid), "gender": str(gender)}
                    patient_context[str(pid)] = entry
                    patient_context[f"Patient/{pid}"] = entry

        results: dict[str, DatasetValidationSummary] = {}

        if "TogoPatient" in selected_profiles and patients_path.exists():
            resources = [_project_patient_row(r) for r in _read_rows("patients.parquet")]
            results["TogoPatient"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_PATIENT
            )

        facility_path = base_dir / "facility.parquet"
        if not facility_path.exists() and dataset_type == "truth":
            ref_path = Path("data/reference/togo_health_geography.parquet")
            if ref_path.exists():
                facility_path = ref_path

        if "TogoLocation" in selected_profiles and facility_path.exists():
            fac_table = pq.read_table(facility_path)
            if limit is not None:
                fac_table = fac_table.slice(0, limit)
            fac_rows = fac_table.to_pylist()
            resources = [_project_location_row(r) for r in fac_rows]
            results["TogoLocation"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_LOCATION
            )

        if "TogoOrganization" in selected_profiles and facility_path.exists():
            fac_table = pq.read_table(facility_path)
            if limit is not None:
                fac_table = fac_table.slice(0, limit)
            fac_rows = fac_table.to_pylist()
            resources = [_project_organization_row(r) for r in fac_rows]
            results["TogoOrganization"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_ORGANIZATION
            )

        if "TogoEncounter" in selected_profiles and (base_dir / "encounters.parquet").exists():
            resources = [_project_encounter_row(r) for r in _read_rows("encounters.parquet")]
            results["TogoEncounter"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_ENCOUNTER
            )

        if "TogoCondition" in selected_profiles and (base_dir / "conditions.parquet").exists():
            resources = [_project_condition_row(r) for r in _read_rows("conditions.parquet")]
            results["TogoCondition"] = self.validate_dataset(
                resources,
                profile_url=URI_PROFILE_CONDITION,
                context_patients=patient_context,
            )

        if "TogoObservation" in selected_profiles and (base_dir / "observations.parquet").exists():
            resources = [_project_observation_row(r) for r in _read_rows("observations.parquet")]
            results["TogoObservation"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_OBSERVATION
            )

        med_file = (
            "medications.parquet"
            if (base_dir / "medications.parquet").exists()
            else "prescriptions.parquet"
        )
        if "TogoMedicationRequest" in selected_profiles and (base_dir / med_file).exists():
            resources = [_project_medication_row(r) for r in _read_rows(med_file)]
            results["TogoMedicationRequest"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_MEDICATION_REQUEST
            )

        if (
            "TogoImmunization" in selected_profiles
            and (base_dir / "immunizations.parquet").exists()
        ):
            resources = [_project_immunization_row(r) for r in _read_rows("immunizations.parquet")]
            results["TogoImmunization"] = self.validate_dataset(
                resources, profile_url=URI_PROFILE_IMMUNIZATION
            )

        if "TogoProcedure" in selected_profiles:
            proc_resources: list[dict[str, Any]] = []
            if (base_dir / "pregnancy.parquet").exists():
                for row in _read_rows("pregnancy.parquet"):
                    if row.get("is_delivery"):
                        proc_resources.append(_project_procedure_from_pregnancy(row))
            elif (base_dir / "conditions.parquet").exists():
                for row in _read_rows("conditions.parquet"):
                    icd = str(row.get("icd10_code") or "")
                    if icd.startswith(("O80", "O82")):
                        proc_resources.append(_project_procedure_from_condition(row))
            if proc_resources:
                results["TogoProcedure"] = self.validate_dataset(
                    proc_resources,
                    profile_url=URI_PROFILE_PROCEDURE,
                    context_patients=patient_context,
                )

        return results


# ==============================================================================
# Fonctions déterministes de projection Parquet -> Ressource FHIR R4 (Togo)
# ==============================================================================


def _project_patient_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet patient vers un dictionnaire conforme à TogoPatient."""
    identifiers: list[dict[str, Any]] = []
    if row.get("mpi_id"):
        identifiers.append({"system": URI_PATIENT_MPI, "value": str(row["mpi_id"])})
    if row.get("identifier_value"):
        identifiers.append(
            {
                "system": str(row.get("identifier_system") or URI_PATIENT_LOCAL),
                "value": str(row["identifier_value"]),
            }
        )
    if row.get("nni"):
        identifiers.append({"system": URI_PATIENT_NNI, "value": str(row["nni"])})

    age_prec_raw = str(row.get("age_precision") or "exact").lower()
    age_code = "YEAR_ONLY" if "approx" in age_prec_raw or "year" in age_prec_raw else "EXACT"
    if "est" in age_prec_raw:
        age_code = "ESTIMATED"

    resource: dict[str, Any] = {
        "resourceType": "Patient",
        "id": str(row["patient_id"]),
        "meta": {"profile": [URI_PROFILE_PATIENT]},
        "gender": str(row.get("gender") or "unknown"),
        "extension": [
            {
                "url": URI_EXT_ESTIMATED_AGE,
                "valueCodeableConcept": {
                    "coding": [{"system": URI_CS_AGE_PRECISION, "code": age_code}]
                },
            }
        ],
    }
    if identifiers:
        resource["identifier"] = identifiers
    if row.get("family_name") or row.get("given_name"):
        name_entry: dict[str, Any] = {"use": "official"}
        if row.get("family_name"):
            name_entry["family"] = str(row["family_name"])
        if row.get("given_name"):
            name_entry["given"] = [str(row["given_name"])]
        resource["name"] = [name_entry]
    birth_date = _format_iso_date(row.get("birth_date"))
    if birth_date:
        resource["birthDate"] = birth_date
    district = row.get("address_district_code") or row.get("residence_district_code")
    region = row.get("address_region_code") or row.get("residence_region_code")
    if district or region or row.get("address_city"):
        addr: dict[str, Any] = {"country": "TG"}
        if district:
            addr["district"] = str(district)
        if region:
            addr["state"] = str(region)
        if row.get("address_city"):
            addr["city"] = str(row["address_city"])
        resource["address"] = [addr]
    return resource


def _project_location_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet formation sanitaire vers TogoLocation."""
    fac_id = str(row.get("facility_id") or row.get("facility_code") or "fosa")
    name = str(row.get("name") or row.get("facility_name") or fac_id)
    resource: dict[str, Any] = {
        "resourceType": "Location",
        "id": fac_id,
        "meta": {"profile": [URI_PROFILE_LOCATION]},
        "status": "active" if row.get("is_active", True) else "inactive",
        "name": name,
    }
    if row.get("facility_code"):
        resource["identifier"] = [{"system": URI_FACILITY, "value": str(row["facility_code"])}]
    category = row.get("category") or row.get("facility_category")
    if category and str(category) in VALID_FACILITY_CATEGORIES:
        resource["type"] = [
            {"coding": [{"system": URI_CS_FACILITY_CATEGORY, "code": str(category)}]}
        ]
    if row.get("district_code") or row.get("region_code"):
        addr: dict[str, Any] = {"country": "TG"}
        if row.get("district_code"):
            addr["district"] = str(row["district_code"])
        if row.get("region_code"):
            addr["state"] = str(row["region_code"])
        resource["address"] = addr
    if row.get("latitude") is not None and row.get("longitude") is not None:
        resource["position"] = {
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
        }
    return resource


def _project_organization_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet formation sanitaire vers TogoOrganization."""
    fac_id = str(row.get("facility_id") or row.get("facility_code") or "org")
    name = str(row.get("name") or row.get("facility_name") or fac_id)
    resource: dict[str, Any] = {
        "resourceType": "Organization",
        "id": fac_id,
        "meta": {"profile": [URI_PROFILE_ORGANIZATION]},
        "active": bool(row.get("is_active", True)),
        "name": name,
    }
    if row.get("facility_code"):
        resource["identifier"] = [{"system": URI_FACILITY, "value": str(row["facility_code"])}]
    return resource


def _project_encounter_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet consultation vers TogoEncounter."""
    enc_class_raw = str(row.get("encounter_class") or "ambulatory").lower()
    act_code, act_display = ENCOUNTER_CLASS_TO_ACTCODE.get(enc_class_raw, ("AMB", "Ambulatoire"))
    resource: dict[str, Any] = {
        "resourceType": "Encounter",
        "id": str(row["encounter_id"]),
        "meta": {"profile": [URI_PROFILE_ENCOUNTER]},
        "identifier": [{"system": URI_ENCOUNTER, "value": str(row["encounter_id"])}],
        "status": str(row.get("status") or "finished"),
        "class": {
            "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
            "code": act_code,
            "display": act_display,
        },
        "subject": {"reference": f"Patient/{row['patient_id']}"},
    }
    start_dt = _format_iso_datetime(
        row.get("period_start") or row.get("start_datetime") or row.get("start_date")
    )
    end_dt = _format_iso_datetime(
        row.get("period_end") or row.get("end_datetime") or row.get("end_date")
    )
    if start_dt or end_dt:
        period: dict[str, str] = {}
        if start_dt:
            period["start"] = start_dt
        if end_dt:
            period["end"] = end_dt
        resource["period"] = period
    if row.get("facility_id"):
        resource["serviceProvider"] = {"reference": f"Organization/{row['facility_id']}"}
    return resource


def _project_condition_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet diagnostic vers TogoCondition."""
    codings: list[dict[str, str]] = []
    group_key = str(row.get("pathology_group") or "").strip().lower()
    if group_key in PATHOLOGY_GROUP_TO_CODE:
        codings.append(
            {
                "system": URI_CS_PRIORITY_PATHOLOGY,
                "code": PATHOLOGY_GROUP_TO_CODE[group_key],
                "display": str(row.get("pathology_group")),
            }
        )
    if row.get("icd10_code"):
        icd_entry = {"system": URI_ICD10, "code": str(row["icd10_code"])}
        if row.get("icd10_display"):
            icd_entry["display"] = str(row["icd10_display"])
        codings.append(icd_entry)
    if row.get("snomed_code"):
        sct_entry = {"system": URI_SNOMED_CT, "code": str(row["snomed_code"])}
        if row.get("snomed_display"):
            sct_entry["display"] = str(row["snomed_display"])
        codings.append(sct_entry)

    resource: dict[str, Any] = {
        "resourceType": "Condition",
        "id": str(row["condition_id"]),
        "meta": {"profile": [URI_PROFILE_CONDITION]},
        "clinicalStatus": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                    "code": str(row.get("clinical_status") or "active"),
                }
            ]
        },
        "code": {
            "coding": codings,
            "text": str(row.get("icd10_display") or row.get("pathology_group") or "Diagnostic"),
        },
        "subject": {"reference": f"Patient/{row['patient_id']}"},
    }
    if row.get("verification_status"):
        resource["verificationStatus"] = {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                    "code": str(row["verification_status"]),
                }
            ]
        }
    if row.get("encounter_id"):
        resource["encounter"] = {"reference": f"Encounter/{row['encounter_id']}"}
    recorded = _format_iso_date(row.get("recorded_date"))
    if recorded:
        resource["recordedDate"] = recorded
    return resource


def _project_observation_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet observation vers TogoObservation."""
    loinc_entry: dict[str, str] = {
        "system": URI_LOINC,
        "code": str(row.get("loinc_code") or "unknown"),
    }
    if row.get("loinc_display"):
        loinc_entry["display"] = str(row["loinc_display"])

    resource: dict[str, Any] = {
        "resourceType": "Observation",
        "id": str(row["observation_id"]),
        "meta": {"profile": [URI_PROFILE_OBSERVATION]},
        "status": "final",
        "code": {"coding": [loinc_entry]},
        "subject": {"reference": f"Patient/{row['patient_id']}"},
    }
    if row.get("encounter_id"):
        resource["encounter"] = {"reference": f"Encounter/{row['encounter_id']}"}
    eff_dt = _format_iso_datetime(
        row.get("effective_datetime")
        or row.get("observation_datetime")
        or row.get("effective_date")
    )
    if eff_dt:
        resource["effectiveDateTime"] = eff_dt

    val_num = (
        row.get("value_quantity")
        if row.get("value_quantity") is not None
        else row.get("value_numeric")
    )
    unit = row.get("value_unit") or row.get("unit")
    if val_num is not None and unit:
        unit_str = str(unit)
        resource["valueQuantity"] = {
            "value": float(val_num),
            "unit": unit_str,
            "system": URI_UCUM,
            "code": unit_str,
        }
    elif row.get("value_string"):
        resource["valueString"] = str(row["value_string"])
    return resource


def _project_medication_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet prescription/médicament vers TogoMedicationRequest."""
    med_id = str(
        row.get("medication_request_id") or row.get("prescription_id") or row.get("medication_id")
    )
    coding: dict[str, str] = {"system": URI_ATC, "code": str(row.get("atc_code") or "unknown")}
    if row.get("atc_display"):
        coding["display"] = str(row["atc_display"])

    resource: dict[str, Any] = {
        "resourceType": "MedicationRequest",
        "id": med_id,
        "meta": {"profile": [URI_PROFILE_MEDICATION_REQUEST]},
        "status": str(row.get("status") or "active"),
        "intent": "order",
        "medicationCodeableConcept": {
            "coding": [coding],
            "text": str(row.get("medication_name") or row.get("atc_display") or coding["code"]),
        },
        "subject": {"reference": f"Patient/{row['patient_id']}"},
    }
    if row.get("encounter_id"):
        resource["encounter"] = {"reference": f"Encounter/{row['encounter_id']}"}
    authored = _format_iso_datetime(row.get("authored_on") or row.get("prescribed_date"))
    if authored:
        resource["authoredOn"] = authored
    if row.get("dosage_instruction"):
        resource["dosageInstruction"] = [{"text": str(row["dosage_instruction"])}]
    return resource


def _project_immunization_row(row: dict[str, Any]) -> dict[str, Any]:
    """Projette une ligne Parquet vaccination PEV vers TogoImmunization."""
    occ_dt = _format_iso_datetime(
        row.get("occurrence_date") or row.get("administered_date") or row.get("administration_date")
    )
    coding: dict[str, str] = {
        "system": URI_CS_PEV_VACCINES,
        "code": str(row.get("vaccine_code") or "BCG"),
    }
    if row.get("vaccine_display") or row.get("vaccine_name"):
        coding["display"] = str(row.get("vaccine_display") or row.get("vaccine_name"))

    resource: dict[str, Any] = {
        "resourceType": "Immunization",
        "id": str(row["immunization_id"]),
        "meta": {"profile": [URI_PROFILE_IMMUNIZATION]},
        "status": str(row.get("status") or "completed"),
        "vaccineCode": {"coding": [coding]},
        "patient": {"reference": f"Patient/{row['patient_id']}"},
        "occurrenceDateTime": occ_dt or "2025-01-01T00:00:00Z",
    }
    if row.get("encounter_id"):
        resource["encounter"] = {"reference": f"Encounter/{row['encounter_id']}"}
    if row.get("lot_number"):
        resource["lotNumber"] = str(row["lot_number"])
    if row.get("dose_number") is not None:
        resource["protocolApplied"] = [
            {
                "doseNumberPositiveInt": int(row["dose_number"]),
                "series": "Calendrier Vaccinal PEV Togo",
            }
        ]
    return resource


def _project_procedure_from_pregnancy(row: dict[str, Any]) -> dict[str, Any]:
    """Projette un accouchement issu de `pregnancy.parquet` vers TogoProcedure."""
    codings: list[dict[str, str]] = []
    if row.get("snomed_code"):
        codings.append(
            {
                "system": URI_SNOMED_CT,
                "code": str(row["snomed_code"]),
                "display": str(row.get("snomed_display") or "Acte obstétrical"),
            }
        )
    if row.get("icd10_code"):
        codings.append(
            {
                "system": URI_ICD10,
                "code": str(row["icd10_code"]),
                "display": str(row.get("icd10_display") or "Accouchement"),
            }
        )
    resource: dict[str, Any] = {
        "resourceType": "Procedure",
        "id": str(row["pregnancy_id"]),
        "meta": {"profile": [URI_PROFILE_PROCEDURE]},
        "status": "completed",
        "code": {"coding": codings, "text": str(row.get("icd10_display") or "Accouchement")},
        "subject": {"reference": f"Patient/{row['patient_id']}"},
    }
    if row.get("encounter_id"):
        resource["encounter"] = {"reference": f"Encounter/{row['encounter_id']}"}
    performed = _format_iso_datetime(row.get("recorded_date"))
    if performed:
        resource["performedDateTime"] = performed
    return resource


def _project_procedure_from_condition(row: dict[str, Any]) -> dict[str, Any]:
    """Projette un acte obstétrical (O80/O82) depuis `data/truth/conditions.parquet`."""
    icd = str(row.get("icd10_code") or "O80")
    snomed = "11466000" if icd.startswith("O82") else "236973005"
    resource: dict[str, Any] = {
        "resourceType": "Procedure",
        "id": f"proc-{row['condition_id']}",
        "meta": {"profile": [URI_PROFILE_PROCEDURE]},
        "status": "completed",
        "code": {
            "coding": [
                {"system": URI_SNOMED_CT, "code": snomed},
                {"system": URI_ICD10, "code": icd},
            ],
            "text": str(row.get("icd10_display") or "Acte obstétrical"),
        },
        "subject": {"reference": f"Patient/{row['patient_id']}"},
    }
    if row.get("encounter_id"):
        resource["encounter"] = {"reference": f"Encounter/{row['encounter_id']}"}
    performed = _format_iso_datetime(row.get("recorded_date"))
    if performed:
        resource["performedDateTime"] = performed
    return resource
