"""Pipeline orchestrateur pour la couche canonique et le Lakehouse Parquet (Étape 9)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.canonical_model.quarantine import QuarantineManager
from src.canonical_model.transformers import (
    AggregateTransformer,
    ConditionTransformer,
    EncounterTransformer,
    FacilityTransformer,
    ImmunizationTransformer,
    MedicationTransformer,
    ObservationTransformer,
    PatientTransformer,
    PregnancyTransformer,
)

if TYPE_CHECKING:
    from src.canonical_model.base import CanonicalBaseModel

logger = logging.getLogger(__name__)

ALL_ENTITIES: tuple[str, ...] = (
    "facility",
    "patient",
    "encounter",
    "condition",
    "observation",
    "medication",
    "immunization",
    "pregnancy",
    "indicator",
)

ENTITY_OUTPUT_FILENAMES: dict[str, str] = {
    "facility": "facility.parquet",
    "patient": "patients.parquet",
    "encounter": "encounters.parquet",
    "condition": "conditions.parquet",
    "observation": "observations.parquet",
    "medication": "medications.parquet",
    "immunization": "immunizations.parquet",
    "pregnancy": "pregnancy.parquet",
    "indicator": "aggregate_indicators.parquet",
}


@dataclass
class PipelineResult:
    """Résultat de l'exécution du pipeline canonique avec accès attributs et dictionnaire."""

    total_accepted: int = 0
    total_quarantined: int = 0
    entity_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    output_files: dict[str, Path] = field(default_factory=dict)
    quarantine_file: Path | None = None
    execution_time_seconds: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)
    is_dry_run: bool = False
    status: str = "success"

    def __post_init__(self) -> None:
        if not self.metrics:
            self.metrics = {
                "total": self.total_accepted + self.total_quarantined,
                "accepted": self.total_accepted,
                "quarantined": self.total_quarantined,
                "counts": self.entity_counts,
                "is_dry_run": self.is_dry_run,
                "execution_time_seconds": self.execution_time_seconds,
                "status": self.status,
            }

    def __getitem__(self, item: str) -> Any:
        if item in ("accepted", "total_accepted"):
            return self.total_accepted
        if item in ("quarantined", "total_quarantined"):
            return self.total_quarantined
        if item == "counts":
            return self.entity_counts
        if item in self.metrics:
            return self.metrics[item]
        if hasattr(self, item):
            return getattr(self, item)
        raise KeyError(item)

    def get(self, item: str, default: Any = None) -> Any:
        try:
            return self[item]
        except KeyError:
            return default

    def __contains__(self, item: str) -> bool:
        return (
            item in ("accepted", "total_accepted", "quarantined", "total_quarantined", "counts")
            or item in self.metrics
            or hasattr(self, item)
        )


class CanonicalPipeline:
    """Orchestrateur unifié pour la conversion Silver -> Lakehouse Canonique."""

    def __init__(
        self,
        silver_dir: Path | str = Path("data/silver"),
        output_dir: Path | str = Path("data/canonical"),
        quarantine_dir: Path | str = Path("data/quarantine"),
        reference_dir: Path | str = Path("data/reference"),
        dhis2_path: Path | str = Path("data/truth/dhis2/dhis2_data_values.parquet"),
        dry_run: bool = False,
        quarantine_manager: QuarantineManager | None = None,
        **kwargs: Any,
    ) -> None:
        self.silver_dir = Path(silver_dir)
        self.output_dir = Path(output_dir)
        self.quarantine_dir = Path(quarantine_dir)
        self.reference_dir = Path(reference_dir)
        self.dhis2_path = Path(dhis2_path)
        self.dry_run = dry_run
        self.qm = (
            quarantine_manager
            if quarantine_manager is not None
            else QuarantineManager(quarantine_dir=self.quarantine_dir)
        )
        self.config = kwargs

    def _find_file(self, primary_path: Path, *fallback_paths: Path) -> Path:
        """Localise un fichier source parmi les chemins prioritaires et de repli."""
        if primary_path.exists():
            return primary_path
        for fb in fallback_paths:
            if fb.exists():
                return fb
        return primary_path

    def _normalize_entity_selection(self, entity: str) -> set[str]:
        """Normalise le sélecteur d'entités en un ensemble d'entités canoniques."""
        ent = entity.strip().lower() if entity else "all"
        if ent in ("all", "*", ""):
            return set(ALL_ENTITIES)

        alias_map: dict[str, str] = {
            "facility": "facility",
            "facilities": "facility",
            "structure": "facility",
            "structures": "facility",
            "patient": "patient",
            "patients": "patient",
            "encounter": "encounter",
            "encounters": "encounter",
            "consultation": "encounter",
            "consultations": "encounter",
            "condition": "condition",
            "conditions": "condition",
            "diagnostic": "condition",
            "diagnostics": "condition",
            "observation": "observation",
            "observations": "observation",
            "examen": "observation",
            "examens": "observation",
            "medication": "medication",
            "medications": "medication",
            "prescription": "medication",
            "prescriptions": "medication",
            "medicament": "medication",
            "médicament": "medication",
            "immunization": "immunization",
            "immunizations": "immunization",
            "vaccination": "immunization",
            "vaccinations": "immunization",
            "pregnancy": "pregnancy",
            "pregnancies": "pregnancy",
            "grossesse": "pregnancy",
            "grossesses": "pregnancy",
            "indicator": "indicator",
            "indicators": "indicator",
            "aggregate": "indicator",
            "aggregates": "indicator",
            "indicateur": "indicator",
            "indicateurs": "indicator",
        }
        resolved = alias_map.get(ent)
        if resolved:
            return {resolved}
        return {ent}

    def run(
        self,
        entity: str = "all",
        dry_run: bool | None = None,
        limit: int | None = None,
    ) -> PipelineResult:
        """Exécute la transformation canonique ordonnancée selon le graphe de dépendances."""
        t0 = time.perf_counter()
        effective_dry_run = self.dry_run if dry_run is None else dry_run
        targets = self._normalize_entity_selection(entity)

        # Caches en mémoire partagés pour les jointures inter-entités
        mpi_map: dict[str, str] = {}
        patients_cache: dict[str, dict[str, Any]] = {}
        encounters_cache: dict[str, dict[str, Any]] = {}
        obs_cache: dict[str, dict[str, Any]] = {}

        records: dict[str, list[CanonicalBaseModel]] = {}
        counts: dict[str, dict[str, int]] = {}
        output_files: dict[str, Path] = {}

        # ----------------------------------------------------------------------
        # Pré-chargement MPI si nécessaire
        # ----------------------------------------------------------------------
        mpi_file = self._find_file(
            self.silver_dir / "patient_mpi_linkage.parquet",
            Path("data/silver/patient_mpi_linkage.parquet"),
        )
        if mpi_file.exists():
            try:
                mpi_df = pq.read_table(mpi_file).to_pandas()
                mpi_map = dict(zip(mpi_df["source_patient_id"], mpi_df["mpi_id"], strict=False))
            except Exception as exc:
                logger.warning("Échec lecture MPI linkage %s: %s", mpi_file, exc)

        # ----------------------------------------------------------------------
        # 1. Facility (Structures géographiques)
        # ----------------------------------------------------------------------
        fac_needed = "facility" in targets
        if fac_needed:
            fac_file = self._find_file(
                self.reference_dir / "togo_health_geography.parquet",
                Path("data/reference/togo_health_geography.parquet"),
                self.silver_dir / "togo_health_geography.parquet",
            )
            if fac_file.exists():
                fac_table = pq.read_table(fac_file)
                if limit and len(targets) == 1:
                    fac_table = fac_table.slice(0, limit)
                transformer = FacilityTransformer(quarantine_manager=self.qm)
                acc, q = transformer.transform_table(fac_table, quarantine=self.qm)
                records["facility"] = acc
                counts["facility"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 2. Patient
        # ----------------------------------------------------------------------
        pat_needed = "patient" in targets or "pregnancy" in targets
        if pat_needed:
            pat_file = self._find_file(
                self.silver_dir / "patients.parquet",
                Path("data/silver/patients.parquet"),
            )
            if pat_file.exists():
                pat_table = pq.read_table(pat_file)
                if limit and targets == {"patient"}:
                    pat_table = pat_table.slice(0, limit)
                transformer = PatientTransformer(quarantine_manager=self.qm, mpi_linkage=mpi_map)
                acc, q = transformer.transform_table(pat_table, quarantine=self.qm, mpi_map=mpi_map)
                for p in acc:
                    patients_cache[p.patient_id] = {
                        "gender": p.gender,
                        "birth_date": p.birth_date,
                        "mpi_id": p.mpi_id,
                    }
                if "patient" in targets:
                    records["patient"] = acc
                    counts["patient"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 3. Encounter (Consultations)
        # ----------------------------------------------------------------------
        enc_needed = "encounter" in targets or "immunization" in targets or "pregnancy" in targets
        if enc_needed:
            enc_file = self._find_file(
                self.silver_dir / "encounters.parquet",
                Path("data/silver/encounters.parquet"),
            )
            if enc_file.exists():
                enc_table = pq.read_table(enc_file)
                if limit and targets == {"encounter"}:
                    enc_table = enc_table.slice(0, limit)
                transformer = EncounterTransformer(quarantine_manager=self.qm, mpi_map=mpi_map)
                acc, q = transformer.transform_table(enc_table, quarantine=self.qm, mpi_map=mpi_map)
                for e in acc:
                    encounters_cache[e.encounter_id] = {
                        "facility_id": e.facility_id,
                        "patient_id": e.patient_id,
                        "mpi_id": e.mpi_id,
                        "start_date": e.start_date,
                    }
                if "encounter" in targets:
                    records["encounter"] = acc
                    counts["encounter"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 4. Clinical: Condition (Diagnostics)
        # ----------------------------------------------------------------------
        smi_condition_dicts: list[dict[str, Any]] = []
        cond_needed = "condition" in targets or "pregnancy" in targets
        if cond_needed:
            cond_file = self._find_file(
                self.silver_dir / "conditions.parquet",
                Path("data/silver/conditions.parquet"),
            )
            if cond_file.exists():
                cond_table = pq.read_table(cond_file)
                if limit and targets == {"condition"}:
                    cond_table = cond_table.slice(0, limit)
                transformer = ConditionTransformer(quarantine_manager=self.qm, mpi_map=mpi_map)
                acc, q = transformer.transform_table(
                    cond_table, quarantine=self.qm, mpi_map=mpi_map
                )
                for c in acc:
                    if c.pathology_group == "SMI":
                        smi_condition_dicts.append(c.model_dump(mode="python"))
                if "condition" in targets:
                    records["condition"] = acc
                    counts["condition"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 5. Clinical: Observation (Examens / Constantes)
        # ----------------------------------------------------------------------
        obs_needed = "observation" in targets or "pregnancy" in targets
        if obs_needed:
            obs_file = self._find_file(
                self.silver_dir / "observations.parquet",
                Path("data/silver/observations.parquet"),
            )
            if obs_file.exists():
                obs_table = pq.read_table(obs_file)
                if limit and targets == {"observation"}:
                    obs_table = obs_table.slice(0, limit)
                transformer = ObservationTransformer(quarantine_manager=self.qm, mpi_map=mpi_map)
                acc, q = transformer.transform_table(obs_table, quarantine=self.qm, mpi_map=mpi_map)
                for o in acc:
                    if o.loinc_code == "11884-4" and o.value_quantity is not None:
                        obs_cache[o.encounter_id] = {"gestational_age_weeks": o.value_quantity}
                if "observation" in targets:
                    records["observation"] = acc
                    counts["observation"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 6. Clinical: Medication (Prescriptions)
        # ----------------------------------------------------------------------
        med_needed = "medication" in targets
        if med_needed:
            med_file = self._find_file(
                self.silver_dir / "prescriptions.parquet",
                Path("data/silver/prescriptions.parquet"),
            )
            if med_file.exists():
                med_table = pq.read_table(med_file)
                if limit and targets == {"medication"}:
                    med_table = med_table.slice(0, limit)
                transformer = MedicationTransformer(quarantine_manager=self.qm, mpi_map=mpi_map)
                acc, q = transformer.transform_table(med_table, quarantine=self.qm, mpi_map=mpi_map)
                records["medication"] = acc
                counts["medication"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 7. Immunization (Vaccinations avec réparation des 28 sentinelles)
        # ----------------------------------------------------------------------
        imm_needed = "immunization" in targets
        if imm_needed:
            imm_file = self._find_file(
                self.silver_dir / "immunizations.parquet",
                Path("data/silver/immunizations.parquet"),
            )
            if imm_file.exists():
                imm_table = pq.read_table(imm_file)
                if limit and targets == {"immunization"}:
                    imm_table = imm_table.slice(0, limit)
                transformer = ImmunizationTransformer(
                    encounters_map=encounters_cache,
                    quarantine_manager=self.qm,
                    mpi_map=mpi_map,
                )
                acc, q = transformer.transform_table(
                    imm_table,
                    quarantine=self.qm,
                    encounters_map=encounters_cache,
                    mpi_map=mpi_map,
                )
                records["immunization"] = acc
                counts["immunization"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # 8. Pregnancy (Suivi prénatal SMI & Veto INV-02)
        # ----------------------------------------------------------------------
        preg_needed = "pregnancy" in targets
        if preg_needed:
            transformer = PregnancyTransformer(
                patients_map=patients_cache,
                obs_map=obs_cache,
                encounters_map=encounters_cache,
                quarantine_manager=self.qm,
            )
            acc_pregs: list[CanonicalBaseModel] = []
            q_pregs = 0
            if smi_condition_dicts:
                iterable_smi = (
                    smi_condition_dicts[:limit]
                    if limit and targets == {"pregnancy"}
                    else smi_condition_dicts
                )
                for smi_row in iterable_smi:
                    instance = transformer.transform_safe(
                        smi_row,
                        patients_map=patients_cache,
                        obs_map=obs_cache,
                        encounters_map=encounters_cache,
                        quarantine=self.qm,
                    )
                    if instance is not None:
                        acc_pregs.append(instance)
                    else:
                        q_pregs += 1
            records["pregnancy"] = acc_pregs
            counts["pregnancy"] = {"accepted": len(acc_pregs), "quarantined": q_pregs}

        # ----------------------------------------------------------------------
        # 9. DHIS2 Aggregate Indicators (Indicateurs agrégés étanches)
        # ----------------------------------------------------------------------
        agg_needed = "indicator" in targets
        if agg_needed:
            agg_file = self._find_file(
                self.dhis2_path,
                Path("data/truth/dhis2/dhis2_data_values.parquet"),
                self.silver_dir / "dhis2_data_values.parquet",
            )
            if agg_file.exists():
                agg_table = pq.read_table(agg_file)
                if limit and targets == {"indicator"}:
                    agg_table = agg_table.slice(0, limit)
                transformer = AggregateTransformer(quarantine_manager=self.qm)
                acc, q = transformer.transform_table(agg_table, quarantine=self.qm)
                records["indicator"] = acc
                counts["indicator"] = {"accepted": len(acc), "quarantined": q}

        # ----------------------------------------------------------------------
        # Persistance Parquet Lakehouse (Uniquement si dry_run=False)
        # ----------------------------------------------------------------------
        if not effective_dry_run:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for ent_key in targets:
                if ent_key in records and records[ent_key]:
                    acc_list = records[ent_key]
                    out_filename = ENTITY_OUTPUT_FILENAMES.get(ent_key, f"{ent_key}.parquet")
                    out_path = self.output_dir / out_filename
                    dicts = [m.model_dump(mode="python") for m in acc_list]
                    df = pd.DataFrame(dicts)
                    table = pa.Table.from_pandas(df, preserve_index=False)
                    pq.write_table(table, out_path, compression="SNAPPY")
                    output_files[ent_key] = out_path

            # Persistance quarantaine
            quarantine_path = self.quarantine_dir / "canonical_quarantine.parquet"
            self.qm.save(quarantine_path)
            quarantine_saved_file = quarantine_path
        else:
            quarantine_saved_file = None

        total_acc = sum(counts[k]["accepted"] for k in targets if k in counts)
        total_q = sum(counts[k]["quarantined"] for k in targets if k in counts)
        t1 = time.perf_counter()

        return PipelineResult(
            total_accepted=total_acc,
            total_quarantined=total_q,
            entity_counts=counts,
            output_files=output_files,
            quarantine_file=quarantine_saved_file,
            execution_time_seconds=t1 - t0,
            is_dry_run=effective_dry_run,
            status="success",
        )

    def execute(self, **kwargs: Any) -> PipelineResult:
        """Alias pour run()."""
        return self.run(**kwargs)

    def __call__(self, **kwargs: Any) -> PipelineResult:
        """Permet l'invocation directe pipeline()."""
        return self.run(**kwargs)


def run_canonical_pipeline(
    silver_dir: Path | str = Path("data/silver"),
    output_dir: Path | str = Path("data/canonical"),
    quarantine_dir: Path | str = Path("data/quarantine"),
    reference_dir: Path | str = Path("data/reference"),
    dhis2_path: Path | str = Path("data/truth/dhis2/dhis2_data_values.parquet"),
    entity: str = "all",
    dry_run: bool = False,
    limit: int | None = None,
    quarantine_manager: QuarantineManager | None = None,
    **kwargs: Any,
) -> PipelineResult:
    """Point d'entrée procédural du pipeline de transformation canonique."""
    pipeline = CanonicalPipeline(
        silver_dir=silver_dir,
        output_dir=output_dir,
        quarantine_dir=quarantine_dir,
        reference_dir=reference_dir,
        dhis2_path=dhis2_path,
        dry_run=dry_run,
        quarantine_manager=quarantine_manager,
        **kwargs,
    )
    return pipeline.run(entity=entity, dry_run=dry_run, limit=limit)
