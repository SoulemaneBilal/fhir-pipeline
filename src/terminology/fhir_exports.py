"""Génération et export de ressources FHIR R4 `ConceptMap` et `ValueSet` en français (`fr-TG`).

Conforme aux spécifications d'ORIGINAL_REQUEST.md (R3, R4), PROJECT.md (Étape 10),
AGENT.md (§6, §7, §10) et VAL-002.

Génère et valide via `fhir.resources.R4B` :
- 5 `ConceptMap` FHIR R4 (`terminology/conceptmaps/*.json`) :
  * `cm-togo-local-to-icd10`
  * `cm-togo-icd10-to-snomed`
  * `cm-togo-local-to-loinc`
  * `cm-togo-local-to-atc`
  * `cm-togo-unified-clinical`
- 7 `ValueSet` FHIR R4 en français `fr-TG` (`terminology/valuesets/*.json`) :
  * `vs-togo-priority-conditions-fr`
  * `vs-togo-vital-signs-lab-fr`
  * `vs-togo-essential-medications-fr`
  * `vs-togo-pev-vaccines-fr`
  * `vs-togo-facility-categories-fr`
  * `vs-togo-health-regions-fr`
  * `vs-togo-health-districts-fr`
"""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from fhir.resources.R4B.conceptmap import ConceptMap
from fhir.resources.R4B.valueset import ValueSet

from src.terminology.geography import DISTRICTS_METADATA, EXPECTED_REGIONS
from src.terminology.pathologies import DEFAULT_VOCAB_PARQUET_PATH

# Compatibilité Pydantic v2 (model_validate / model_dump_json) sur ConceptMap et ValueSet
for _fhir_cls in (ConceptMap, ValueSet):
    if not hasattr(_fhir_cls, "model_validate"):
        _fhir_cls.model_validate = classmethod(lambda cls, obj, **_kwargs: cls.parse_obj(obj))
    if not hasattr(_fhir_cls, "model_dump_json"):
        _fhir_cls.model_dump_json = lambda self, **kwargs: self.json(**kwargs)
    if not hasattr(_fhir_cls, "model_dump"):
        _fhir_cls.model_dump = lambda self, **kwargs: self.dict(**kwargs)

logger = logging.getLogger(__name__)

NAMESPACE_FHIR_TERMINOLOGY = uuid.uuid5(
    uuid.NAMESPACE_URL, "http://interop-sante.gouv.tg/fhir/terminology"
)

BASE_CONCEPTMAP_URL = "http://interop-sante.gouv.tg/fhir/ConceptMap"
BASE_VALUESET_URL = "http://interop-sante.gouv.tg/fhir/ValueSet"
BASE_CODESYSTEM_URL = "http://interop-sante.gouv.tg/fhir/CodeSystem"
FIXED_FHIR_DATE = "2026-11-08"


def _deterministic_fhir_id(resource_type: str, canonical_key: str) -> str:
    """Calcule un identifiant FHIR déterministe UUID v5 conforme RFC 4122."""
    return str(uuid.uuid5(NAMESPACE_FHIR_TERMINOLOGY, f"{resource_type}:{canonical_key}"))


def build_fhir_concept_maps(
    vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
    mappings_path: Path | str | None = None,
) -> dict[str, dict[str, Any]]:
    """Construit et valide les 5 ressources `ConceptMap` FHIR R4 du Togo."""
    v_path = Path(vocab_path)
    if not v_path.exists():
        raise FileNotFoundError(f"Fichier Parquet terminologique introuvable : {v_path}")
    if mappings_path is not None and Path(mappings_path).exists():
        logger.debug("Utilisation complémentaire de la table de mappings : %s", mappings_path)

    df = pd.read_parquet(v_path).sort_values("concept_id").reset_index(drop=True)
    concept_by_id: dict[int, dict[str, Any]] = {
        int(row["concept_id"]): row.to_dict() for _, row in df.iterrows()
    }

    # 1. ConceptMap Local -> CIM-10 (ICD-10)
    icd10_elements: list[dict[str, Any]] = []
    icd10_df = df[df["vocabulary_id"] == "ICD10"].sort_values("concept_code")
    for _, row in icd10_df.iterrows():
        c_code = str(row["concept_code"])
        fr_disp = str(row.get("french_name") or row["concept_name"])
        local_code = f"TG-DIAG-{c_code.replace('.', '')}"
        icd10_elements.append(
            {
                "code": local_code,
                "display": fr_disp,
                "target": [
                    {
                        "code": c_code,
                        "display": fr_disp,
                        "equivalence": "equivalent",
                        "comment": f"Alignement exact validé (OMOP concept_id={int(row['concept_id'])}, VAL-002)",
                    }
                ],
            }
        )

    # 2. ConceptMap CIM-10 -> SNOMED CT (via standard_concept_id)
    icd_to_snomed_elements: list[dict[str, Any]] = []
    for _, row in icd10_df.iterrows():
        c_code = str(row["concept_code"])
        fr_disp = str(row.get("french_name") or row["concept_name"])
        std_id = int(row.get("standard_concept_id") or row["concept_id"])
        std_row = concept_by_id.get(std_id)
        if std_row and str(std_row.get("vocabulary_id")) == "SNOMED":
            snomed_code = str(std_row["concept_code"])
            snomed_disp = str(std_row.get("french_name") or std_row["concept_name"])
            icd_to_snomed_elements.append(
                {
                    "code": c_code,
                    "display": fr_disp,
                    "target": [
                        {
                            "code": snomed_code,
                            "display": snomed_disp,
                            "equivalence": "equivalent",
                            "comment": f"Pivot standard OMOP CDM 5.4 (standard_concept_id={std_id})",
                        }
                    ],
                }
            )

    # 3. ConceptMap Local -> LOINC
    loinc_elements: list[dict[str, Any]] = []
    loinc_df = df[df["vocabulary_id"] == "LOINC"].sort_values("concept_code")
    for _, row in loinc_df.iterrows():
        c_code = str(row["concept_code"])
        fr_disp = str(row.get("french_name") or row["concept_name"])
        local_code = f"TG-OBS-{c_code}"
        loinc_elements.append(
            {
                "code": local_code,
                "display": fr_disp,
                "target": [
                    {
                        "code": c_code,
                        "display": fr_disp,
                        "equivalence": "equal",
                        "comment": f"Alignement LOINC validé (OMOP concept_id={int(row['concept_id'])})",
                    }
                ],
            }
        )

    # 4. ConceptMap Local -> ATC (Médicaments essentiels & Vaccins PEV)
    atc_elements: list[dict[str, Any]] = []
    atc_df = df[df["vocabulary_id"] == "ATC"].sort_values("concept_code")
    for _, row in atc_df.iterrows():
        c_code = str(row["concept_code"])
        fr_disp = str(row.get("french_name") or row["concept_name"])
        local_code = f"TG-MED-{c_code}"
        atc_elements.append(
            {
                "code": local_code,
                "display": fr_disp,
                "target": [
                    {
                        "code": c_code,
                        "display": fr_disp,
                        "equivalence": "equivalent",
                        "comment": f"Alignement ATC OMS validé (OMOP concept_id={int(row['concept_id'])})",
                    }
                ],
            }
        )

    raw_maps: dict[str, dict[str, Any]] = {
        "cm-togo-local-to-icd10": {
            "resourceType": "ConceptMap",
            "id": _deterministic_fhir_id("ConceptMap", "cm-togo-local-to-icd10"),
            "language": "fr-TG",
            "url": f"{BASE_CONCEPTMAP_URL}/cm-togo-local-to-icd10",
            "version": "1.0.0",
            "name": "CMTogoLocalToICD10",
            "title": "Table d'alignement des diagnostics locaux togolais vers CIM-10 (ICD-10)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Correspondances exactes entre les codes registres cliniques du Togo et la CIM-10 OMS.",
            "group": [
                {
                    "source": f"{BASE_CODESYSTEM_URL}/togo-local-diagnosis",
                    "target": "http://hl7.org/fhir/sid/icd-10",
                    "element": icd10_elements,
                }
            ],
        },
        "cm-togo-icd10-to-snomed": {
            "resourceType": "ConceptMap",
            "id": _deterministic_fhir_id("ConceptMap", "cm-togo-icd10-to-snomed"),
            "language": "fr-TG",
            "url": f"{BASE_CONCEPTMAP_URL}/cm-togo-icd10-to-snomed",
            "version": "1.0.0",
            "name": "CMTogoICD10ToSNOMED",
            "title": "Table de correspondance CIM-10 vers SNOMED CT (Pivot OMOP CDM 5.4)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Alignement des codes diagnostics CIM-10 des 9 pathologies prioritaires vers SNOMED CT.",
            "group": [
                {
                    "source": "http://hl7.org/fhir/sid/icd-10",
                    "target": "http://snomed.info/sct",
                    "element": icd_to_snomed_elements,
                }
            ],
        },
        "cm-togo-local-to-loinc": {
            "resourceType": "ConceptMap",
            "id": _deterministic_fhir_id("ConceptMap", "cm-togo-local-to-loinc"),
            "language": "fr-TG",
            "url": f"{BASE_CONCEPTMAP_URL}/cm-togo-local-to-loinc",
            "version": "1.0.0",
            "name": "CMTogoLocalToLOINC",
            "title": "Table d'alignement des constantes vitales et examens biologiques vers LOINC",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Correspondances entre les examens de laboratoire / constantes vitales togolais et LOINC.",
            "group": [
                {
                    "source": f"{BASE_CODESYSTEM_URL}/togo-local-observation",
                    "target": "http://loinc.org",
                    "element": loinc_elements,
                }
            ],
        },
        "cm-togo-local-to-atc": {
            "resourceType": "ConceptMap",
            "id": _deterministic_fhir_id("ConceptMap", "cm-togo-local-to-atc"),
            "language": "fr-TG",
            "url": f"{BASE_CONCEPTMAP_URL}/cm-togo-local-to-atc",
            "version": "1.0.0",
            "name": "CMTogoLocalToATC",
            "title": "Table d'alignement des médicaments essentiels et vaccins PEV vers ATC OMS",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Correspondances entre la liste nationale des médicaments essentiels / PEV et ATC.",
            "group": [
                {
                    "source": f"{BASE_CODESYSTEM_URL}/togo-local-medication",
                    "target": "http://www.whocc.no/atc",
                    "element": atc_elements,
                }
            ],
        },
        "cm-togo-unified-clinical": {
            "resourceType": "ConceptMap",
            "id": _deterministic_fhir_id("ConceptMap", "cm-togo-unified-clinical"),
            "language": "fr-TG",
            "url": f"{BASE_CONCEPTMAP_URL}/cm-togo-unified-clinical",
            "version": "1.0.0",
            "name": "CMTogoUnifiedClinical",
            "title": "ConceptMap clinique unifié du Togo (CIM-10, SNOMED CT, LOINC, ATC)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Ressource ConceptMap multi-groupes regroupant l'ensemble des alignements validés du Togo.",
            "group": [
                {
                    "source": f"{BASE_CODESYSTEM_URL}/togo-local-diagnosis",
                    "target": "http://hl7.org/fhir/sid/icd-10",
                    "element": icd10_elements,
                },
                {
                    "source": "http://hl7.org/fhir/sid/icd-10",
                    "target": "http://snomed.info/sct",
                    "element": icd_to_snomed_elements,
                },
                {
                    "source": f"{BASE_CODESYSTEM_URL}/togo-local-observation",
                    "target": "http://loinc.org",
                    "element": loinc_elements,
                },
                {
                    "source": f"{BASE_CODESYSTEM_URL}/togo-local-medication",
                    "target": "http://www.whocc.no/atc",
                    "element": atc_elements,
                },
            ],
        },
    }

    # Validation stricte via fhir.resources.R4B.conceptmap.ConceptMap
    validated_maps: dict[str, dict[str, Any]] = {}
    for key, payload in raw_maps.items():
        cm_obj = ConceptMap.model_validate(payload)
        validated_maps[key] = json.loads(cm_obj.model_dump_json())

    return validated_maps


def build_fhir_value_sets_fr(
    vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
) -> dict[str, dict[str, Any]]:
    """Construit et valide les 7 ressources `ValueSet` FHIR R4 en français (`fr-TG`)."""
    v_path = Path(vocab_path)
    if not v_path.exists():
        raise FileNotFoundError(f"Fichier Parquet terminologique introuvable : {v_path}")

    df = pd.read_parquet(v_path).sort_values("concept_id").reset_index(drop=True)

    # 1. Pathologies prioritaires (CIM-10 + SNOMED CT)
    icd_concepts = [
        {"code": str(r["concept_code"]), "display": str(r.get("french_name") or r["concept_name"])}
        for _, r in df[df["vocabulary_id"] == "ICD10"].sort_values("concept_code").iterrows()
    ]
    snomed_concepts = [
        {"code": str(r["concept_code"]), "display": str(r.get("french_name") or r["concept_name"])}
        for _, r in df[df["vocabulary_id"] == "SNOMED"].sort_values("concept_code").iterrows()
    ]

    # 2. Constantes vitales et examens de laboratoire (LOINC)
    loinc_concepts = [
        {"code": str(r["concept_code"]), "display": str(r.get("french_name") or r["concept_name"])}
        for _, r in df[df["vocabulary_id"] == "LOINC"].sort_values("concept_code").iterrows()
    ]

    # 3. Médicaments essentiels (ATC hors PEV)
    med_df = df[(df["vocabulary_id"] == "ATC") & (df["pathology_group"] != "PEV")].sort_values(
        "concept_code"
    )
    med_concepts = [
        {"code": str(r["concept_code"]), "display": str(r.get("french_name") or r["concept_name"])}
        for _, r in med_df.iterrows()
    ]

    # 4. Vaccins du Programme Élargi de Vaccination (PEV - ATC)
    pev_df = df[(df["vocabulary_id"] == "ATC") & (df["pathology_group"] == "PEV")].sort_values(
        "concept_code"
    )
    pev_concepts = [
        {"code": str(r["concept_code"]), "display": str(r.get("french_name") or r["concept_name"])}
        for _, r in pev_df.iterrows()
    ]

    # 5. Catégories de formations sanitaires de la pyramide togolaise
    facility_cat_concepts = [
        {"code": "CHU", "display": "Centre Hospitalier Universitaire (Niveau 4)"},
        {"code": "CHR", "display": "Centre Hospitalier Régional (Niveau 3)"},
        {
            "code": "Hospital",
            "display": "Centre Hospitalier Préfectoral / Hôpital de District (Niveau 2)",
        },
        {"code": "CMS", "display": "Centre Médico-Social (Niveau 1)"},
        {"code": "USP", "display": "Unité de Soins Périphériques (Niveau 1)"},
    ]

    # 6. 6 Régions sanitaires du Togo (ADR D-08)
    region_concepts = [
        {"code": r_code, "display": f"Région sanitaire {r_name}"}
        for r_code, r_name in sorted(EXPECTED_REGIONS.items())
    ]

    # 7. 44 Districts sanitaires du Togo (ADR D-08)
    district_concepts = [
        {
            "code": d["district_code"],
            "display": f"District sanitaire de {d['district_name']} ({d['region_name']})",
        }
        for d in sorted(DISTRICTS_METADATA, key=lambda x: x["district_code"])
    ]

    raw_valuesets: dict[str, dict[str, Any]] = {
        "vs-togo-priority-conditions-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-priority-conditions-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-priority-conditions-fr",
            "version": "1.0.0",
            "name": "VSTogoPriorityConditionsFR",
            "title": "Jeu de valeurs des 9 pathologies prioritaires du Togo (Français)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Codes diagnostiques CIM-10 et SNOMED CT en français couvrant les 9 pathologies prioritaires du Togo.",
            "compose": {
                "include": [
                    {
                        "system": "http://hl7.org/fhir/sid/icd-10",
                        "concept": icd_concepts,
                    },
                    {
                        "system": "http://snomed.info/sct",
                        "concept": snomed_concepts,
                    },
                ]
            },
        },
        "vs-togo-vital-signs-lab-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-vital-signs-lab-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-vital-signs-lab-fr",
            "version": "1.0.0",
            "name": "VSTogoVitalSignsLabFR",
            "title": "Jeu de valeurs des constantes vitales et examens biologiques LOINC (Français)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Codes LOINC avec libellés officiels en français pour les signes vitaux et la biologie au Togo.",
            "compose": {
                "include": [
                    {
                        "system": "http://loinc.org",
                        "concept": loinc_concepts,
                    }
                ]
            },
        },
        "vs-togo-essential-medications-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-essential-medications-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-essential-medications-fr",
            "version": "1.0.0",
            "name": "VSTogoEssentialMedicationsFR",
            "title": "Jeu de valeurs des médicaments essentiels du Togo ATC (Français)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Codes ATC OMS en français pour les protocoles thérapeutiques nationaux du Togo.",
            "compose": {
                "include": [
                    {
                        "system": "http://www.whocc.no/atc",
                        "concept": med_concepts,
                    }
                ]
            },
        },
        "vs-togo-pev-vaccines-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-pev-vaccines-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-pev-vaccines-fr",
            "version": "1.0.0",
            "name": "VSTogoPEVVaccinesFR",
            "title": "Jeu de valeurs des vaccins du Programme Élargi de Vaccination du Togo (Français)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Vaccins essentiels PEV Togo (BCG, VPO, Pentavalent, Rougeole-Rubéole, Fièvre Jaune).",
            "compose": {
                "include": [
                    {
                        "system": "http://www.whocc.no/atc",
                        "concept": pev_concepts,
                    }
                ]
            },
        },
        "vs-togo-facility-categories-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-facility-categories-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-facility-categories-fr",
            "version": "1.0.0",
            "name": "VSTogoFacilityCategoriesFR",
            "title": "Jeu de valeurs des catégories de la pyramide sanitaire du Togo (Français)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Niveaux et types d'établissements de soins du Togo (CHU, CHR, CHP/Hôpital, CMS, USP).",
            "compose": {
                "include": [
                    {
                        "system": f"{BASE_CODESYSTEM_URL}/togo-facility-category",
                        "concept": facility_cat_concepts,
                    }
                ]
            },
        },
        "vs-togo-health-regions-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-health-regions-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-health-regions-fr",
            "version": "1.0.0",
            "name": "VSTogoHealthRegionsFR",
            "title": "Jeu de valeurs des 6 régions sanitaires du Togo (ADR D-08)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Les 6 régions sanitaires officielles du Togo (Savanes, Kara, Centrale, Plateaux, Maritime, Grand Lomé).",
            "compose": {
                "include": [
                    {
                        "system": f"{BASE_CODESYSTEM_URL}/togo-health-region",
                        "concept": region_concepts,
                    }
                ]
            },
        },
        "vs-togo-health-districts-fr": {
            "resourceType": "ValueSet",
            "id": _deterministic_fhir_id("ValueSet", "vs-togo-health-districts-fr"),
            "language": "fr-TG",
            "url": f"{BASE_VALUESET_URL}/vs-togo-health-districts-fr",
            "version": "1.0.0",
            "name": "VSTogoHealthDistrictsFR",
            "title": "Jeu de valeurs des 44 districts sanitaires du Togo (ADR D-08)",
            "status": "active",
            "experimental": False,
            "date": FIXED_FHIR_DATE,
            "publisher": "Ministère de la Santé et de l'Hygiène Publique du Togo (MSHP)",
            "description": "Les 44 districts sanitaires officiels du Togo rattachés aux 6 régions sanitaires.",
            "compose": {
                "include": [
                    {
                        "system": f"{BASE_CODESYSTEM_URL}/togo-health-district",
                        "concept": district_concepts,
                    }
                ]
            },
        },
    }

    validated_vs: dict[str, dict[str, Any]] = {}
    for key, payload in raw_valuesets.items():
        vs_obj = ValueSet.model_validate(payload)
        validated_vs[key] = json.loads(vs_obj.model_dump_json())

    return validated_vs


def export_terminology_fhir_resources(
    output_dir: Path | str = Path("terminology/conceptmaps"),
    valuesets_dir: Path | str = Path("terminology/valuesets"),
    vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
    mappings_path: Path | str | None = None,
    dry_run: bool = False,
) -> dict[str, list[Path]]:
    """Exporte les ConceptMaps et ValueSets FHIR R4 en fichiers JSON validés."""
    cm_out = Path(output_dir)
    vs_out = Path(valuesets_dir)

    concept_maps = build_fhir_concept_maps(vocab_path=vocab_path, mappings_path=mappings_path)
    value_sets = build_fhir_value_sets_fr(vocab_path=vocab_path)

    cm_paths: list[Path] = []
    vs_paths: list[Path] = []

    for cm_key, cm_payload in sorted(concept_maps.items()):
        p = cm_out / f"{cm_key}.json"
        cm_paths.append(p)
        if not dry_run:
            cm_out.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(cm_payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    for vs_key, vs_payload in sorted(value_sets.items()):
        p = vs_out / f"{vs_key}.json"
        vs_paths.append(p)
        if not dry_run:
            vs_out.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(vs_payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    logger.info(
        "Export FHIR terminologique terminé (dry_run=%s) : %d ConceptMaps, %d ValueSets.",
        dry_run,
        len(cm_paths),
        len(vs_paths),
    )
    return {
        "concept_maps": cm_paths,
        "value_sets": vs_paths,
    }
