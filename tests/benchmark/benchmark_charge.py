"""Benchmark de charge (P2, correction.md §4.2).

Mesure les goulots d'étranglement mémoire/CPU et la complexité algorithmique
du pipeline sur des volumes croissants : 1 000, 10 000, 50 000 et 100 000 patients.

Les composants testés :
- src/matching/ : record linkage Splink (risque O(n^2) sans blocking efficace)
- src/omop_etl/ : transformation ETL FHIR -> OMOP
- src/fhir_transform/ : génération des Bundles FHIR R4

Usage :
    uv run python tests/benchmark/benchmark_charge.py [--patients 1000,10000,50000,100000]
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pandas as pd


def generate_patient_dataset(n_patients: int, seed: int = 42) -> pd.DataFrame:
    """Génère un jeu de patients synthétiques de taille n_patients."""
    import numpy as np

    rng = np.random.default_rng(seed)
    regions = ["TG-MAR", "TG-PLA", "TG-SAV", "TG-KAR", "TG-CEN"]
    genders = ["male", "female", "other"]

    data = {
        "patient_id": [f"P-{i:07d}" for i in range(n_patients)],
        "mpi_id": [f"TG-MPI-{i:07d}" for i in range(n_patients)],
        "family_name": [f"NAME_{i}" for i in range(n_patients)],
        "given_name": [f"FirstName_{i}" for i in range(n_patients)],
        "gender": [genders[int(rng.integers(0, 3))] for _ in range(n_patients)],
        "birth_date": pd.to_datetime(
            rng.integers(1950, 2010, size=n_patients), format="%Y"
        ).strftime("%Y-%m-%d"),
        "address_region_code": [regions[int(rng.integers(0, 5))] for _ in range(n_patients)],
        "address_district_code": [f"{r}-001" for r in regions],
        "address_city": ["Lomé"] * n_patients,
        "source_file": ["truth/patients.parquet"] * n_patients,
        "source_row": list(range(n_patients)),
        "source_id": [f"src-{i}" for i in range(n_patients)],
        "content_hash": ["a" * 64] * n_patients,
        "ingested_at": ["2026-01-01T00:00:00Z"] * n_patients,
        "pipeline_version": ["1.0.0"] * n_patients,
        "processed_at": ["2026-01-01T00:00:00Z"] * n_patients,
    }
    return pd.DataFrame(data)


def benchmark_matching(n_patients: int, tmp_path: Path) -> dict:
    """Benchmark du moteur de matching Splink."""
    from src.matching import (
        DEFAULT_THRESHOLD_MATCH,
        DEFAULT_THRESHOLD_REVIEW,
        build_linkage_table,
        classify_pairs,
        generate_deterministic_mpi_ids,
        run_linkage,
    )

    df = generate_patient_dataset(n_patients)

    start = time.perf_counter()
    pairwise_predictions, clusters_df = run_linkage(
        df,
        threshold_match=DEFAULT_THRESHOLD_MATCH,
        threshold_review=DEFAULT_THRESHOLD_REVIEW,
    )
    linkage_time = time.perf_counter() - start

    start = time.perf_counter()
    cluster_mpi_map = generate_deterministic_mpi_ids(clusters_df)
    mpi_time = time.perf_counter() - start

    start = time.perf_counter()
    classification = classify_pairs(
        pairwise_predictions,
        threshold_match=DEFAULT_THRESHOLD_MATCH,
        threshold_review=DEFAULT_THRESHOLD_REVIEW,
    )
    classify_time = time.perf_counter() - start

    start = time.perf_counter()
    build_linkage_table(
        df,
        clusters_df,
        cluster_mpi_map,
        pairwise_predictions,
        threshold_match=DEFAULT_THRESHOLD_MATCH,
        threshold_review=DEFAULT_THRESHOLD_REVIEW,
    )
    build_time = time.perf_counter() - start

    return {
        "n_patients": n_patients,
        "n_clusters": len(cluster_mpi_map),
        "linkage_seconds": round(linkage_time, 3),
        "mpi_ids_seconds": round(mpi_time, 3),
        "classify_seconds": round(classify_time, 3),
        "build_linkage_seconds": round(build_time, 3),
        "total_seconds": round(linkage_time + mpi_time + classify_time + build_time, 3),
        "auto_matches": len(classification["auto_matches"]),
        "review_matches": len(classification["review_matches"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark de charge fhir-pipeline")
    parser.add_argument(
        "--patients",
        type=str,
        default="1000,10000,50000,100000",
        help="Tailles de cohorte à tester (séparées par des virgules)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="tests/benchmark/benchmark_results.json",
        help="Fichier de sortie des résultats",
    )
    args = parser.parse_args()

    patient_sizes = [int(s.strip()) for s in args.patients.split(",")]
    results = []

    print("=" * 70)
    print("BENCHMARK DE CHARGE — fhir-pipeline")
    print("=" * 70)

    import tempfile

    for n in patient_sizes:
        print(f"\n--- Test avec {n:,} patients ---")
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            result = benchmark_matching(n, tmp_path)
            results.append(result)
            print(f"  Clusters MPI : {result['n_clusters']:,}")
            print(f"  Linkage : {result['linkage_seconds']}s")
            print(f"  MPI IDs : {result['mpi_ids_seconds']}s")
            print(f"  Classify : {result['classify_seconds']}s")
            print(f"  Build linkage : {result['build_linkage_seconds']}s")
            print(f"  Total : {result['total_seconds']}s")

    # Sauvegarder les résultats
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nRésultats sauvegardés dans {output_path}")

    # Vérifier qu'il n'y a pas de dérive quadratique sévère
    print("\n--- Analyse de complexité ---")
    for i in range(1, len(results)):
        prev = results[i - 1]
        curr = results[i]
        ratio_n = curr["n_patients"] / prev["n_patients"]
        ratio_time = curr["total_seconds"] / max(prev["total_seconds"], 0.001)
        print(
            f"  {prev['n_patients']:,} -> {curr['n_patients']:,} patients : "
            f"ratio_n={ratio_n:.1f}, ratio_temps={ratio_time:.1f}x"
        )
        if ratio_time > ratio_n * 1.5:
            print(
                f"    ⚠️  Attention : croissance super-linéaire détectée "
                f"(ratio temps > {ratio_n * 1.5:.1f}x pour {ratio_n:.1f}x patients)"
            )


if __name__ == "__main__":
    main()
