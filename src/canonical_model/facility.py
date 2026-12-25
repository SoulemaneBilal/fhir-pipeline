"""Entité canonique CanonicalFacility (Structure).

Entité Structure Canonique représentant une formation sanitaire de la pyramide togolaise.
Conforme aux spécifications du modèle canonique Pydantic v2 strict (INV-01).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from src.canonical_model.base import CanonicalBaseModel


class CanonicalFacility(CanonicalBaseModel):
    """Entité Structure Canonique représentant une formation sanitaire de la pyramide togolaise."""

    facility_id: str = Field(..., min_length=1, description="UUID v5 de la structure de soins")
    facility_code: str | None = Field(default=None, description="Code officiel FOSA TG-FAC-XXX")
    name: str = Field(..., min_length=1, description="Nom officiel de la structure")
    normalized_name: str | None = Field(default=None, description="Nom normalisé en minuscules")
    category: Literal["CHU", "CHR", "CHP", "CMS", "USP", "Hospital"] = Field(
        ..., description="Catégorie opérationnelle de l'établissement"
    )
    pyramid_level: int = Field(..., ge=1, le=4, description="Échelon sanitaire 1 à 4")
    district_code: str = Field(..., min_length=1, description="Code officiel du district sanitaire")
    district_name: str | None = Field(default=None, description="Nom lisible du district")
    region_code: str = Field(..., min_length=1, description="Code officiel de région sanitaire")
    region_name: str | None = Field(default=None, description="Libellé de la région sanitaire")
    country_code: Literal["TG"] = Field(default="TG", description="Code ISO pays Togo")
    country_name: Literal["Togo"] = Field(default="Togo", description="Nom officiel du pays")
    parent_id: str | None = Field(default=None, description="UUID v5 de la structure parente")
    is_active: bool = Field(default=True, description="Statut opérationnel actif")
    latitude: float | None = Field(
        default=None, ge=-90.0, le=90.0, description="Latitude décimale WGS84"
    )
    longitude: float | None = Field(
        default=None, ge=-180.0, le=180.0, description="Longitude décimale WGS84"
    )

    @property
    def facility_name(self) -> str:
        return self.name

    @property
    def facility_type(self) -> str:
        return self.category

    @property
    def region(self) -> str:
        return self.region_code

    @property
    def district(self) -> str:
        return self.district_code

    @model_validator(mode="before")
    @classmethod
    def _remap_facility_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        # Remap facility_name -> name
        if "name" not in d and "facility_name" in d:
            d["name"] = d.pop("facility_name")
        elif "facility_name" in d and "name" in d:
            d.pop("facility_name")

        # Remap facility_type -> category
        if "category" not in d and "facility_type" in d:
            d["category"] = d.pop("facility_type")
        elif "facility_type" in d and "category" in d:
            d.pop("facility_type")

        # Remap region -> region_code
        if "region_code" not in d and "region" in d:
            d["region_code"] = d.pop("region")
        elif "region" in d and "region_code" in d:
            d.pop("region")

        # Remap district -> district_code
        if "district_code" not in d and "district" in d:
            d["district_code"] = d.pop("district")
        elif "district" in d and "district_code" in d:
            d.pop("district")

        # Dérivation automatique de pyramid_level si non fourni
        if "pyramid_level" not in d or d["pyramid_level"] is None:
            cat = d.get("category")
            mapping = {"CHU": 4, "CHR": 3, "CHP": 2, "Hospital": 2, "CMS": 1, "USP": 1}
            if cat in mapping:
                d["pyramid_level"] = mapping[cat]

        return d


# Alias bilingues et de commodité
Structure = CanonicalFacility
