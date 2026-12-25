"""Jeu de test externe indépendant — données synthétiques dégradées simulant
des exports réels hétérogènes (DHIS2, Excel, CSV propriétaires).

Ce jeu de données est généré INDÉPENDAMMENT de src/generation/ pour éviter
le biais de circularité (auto-évaluation sur données propres). Il simule
des données réelles dégradées : dates hétérogènes, patronymes altérés,
libellés libres, valeurs manquantes, doublons partiels.

Conforme au P2 du correction.md §4.1 : "Créer un jeu de test indépendant
(ex. données publiques type Synthea, démo OpenMRS ou export CSV volontairement
dégradé sans partager les dictionnaires de src/generation/)".
"""

from __future__ import annotations

import pandas as pd


def generate_external_degraded_dataset(output_dir: str = "tests/external_data") -> None:
    """Génère un jeu de données externes dégradées simulant des sources réelles."""
    import os

    os.makedirs(output_dir, exist_ok=True)

    # --- Patients (simulant un export Excel multi-onglets d'un logiciel propriétaire) ---
    patients = pd.DataFrame(
        {
            "patient_id": [
                "P-2025-0001",
                "P-2025-0002",
                "P-2025-0003",
                "P-2025-0004",
                "P-2025-0005",
                "P-2025-0006",
                "P-2025-0007",
                "P-2025-0008",
            ],
            "nom": [
                "DOE",
                "Smith",
                "Koffi",
                "DOE ",  # espace trailing (dégradation)
                "KOFFI",  # doublon partiel de Koffi (majuscules)
                "Mensah",
                None,  # nom manquant (dégradation)
                "AKPUE",
            ],
            "prenom": [
                "John",
                "Jane",
                "Kwame",
                "John",  # doublon exact avec DOE (même nom/prénom)
                "KWAME",  # majuscules
                "Ama",
                "Esi",
                "Nakou",
            ],
            "date_naissance": [
                "1980-06-15",
                "15/03/1985",  # format jour/mois/année (dégradation)
                "1990-01-20",
                "1980-06-15",
                "01/20/1990",  # format mois/jour/année (dégradation)
                "1988-11-05",
                "1975-03-10",
                None,  # date manquante
            ],
            "sexe": ["M", "F", "M", "M", "M", "F", "F", "M"],
            "telephone": [
                "+22890123456",
                "+22891234567",
                None,
                "+22890123456",  # doublon de téléphone
                "+22892345678",
                "+22893456789",
                "+22894567890",
                "+22895678901",
            ],
            "region": [
                "Maritime",
                "Maritime",
                "Plateaux",
                "Maritime",
                "Plateaux",
                "Savanes",
                "Kara",
                "Centrale",
            ],
        }
    )
    patients.to_parquet(f"{output_dir}/patients_external.parquet", index=False)

    # --- Consultations (simulant un export CSV d'un logiciel clinique propriétaire) ---
    consultations = pd.DataFrame(
        {
            "consult_id": ["C-001", "C-002", "C-003", "C-004", "C-005", "C-006"],
            "patient_ref": [
                "P-2025-0001",
                "P-2025-0002",
                "P-2025-0003",
                "P-2025-0001",
                "P-2025-0005",
                None,
            ],
            "date_consult": [
                "2025-01-10",
                "2025-01-11",
                None,
                "2025-01-10",
                "2025-02-15",
                "2025-02-20",
            ],
            "diagnostic_libelle": [
                "palu simple",
                "Paludisme non compliqué",
                "PALUDISME",
                "palu simple",  # doublon de libellé
                "IRA fébrile",
                "Diarrhée aiguë",
            ],
            "code_cim10": ["B50.9", None, "B54", "B50.9", "J06.9", "A09.0"],
            "medicament": ["Coartem", "Coartem", None, "Coartem", "Amoxicilline", "SRO + Zinc"],
        }
    )
    consultations.to_parquet(f"{output_dir}/consultations_external.parquet", index=False)

    # --- Agrégats DHIS2 simulés (données agrégées, pas individuelles) ---
    dhis2_aggregates = pd.DataFrame(
        {
            "periode": ["202501", "202501", "202501", "202502", "202502", "202502"],
            "district": [
                "TG-MAR-001",
                "TG-PLA-002",
                "TG-SAV-003",
                "TG-MAR-001",
                "TG-PLA-002",
                "TG-KAR-004",
            ],
            "indicateur": [
                "Nombre de cas de paludisme",
                "Nombre de cas de paludisme",
                "Nombre de cas de paludisme",
                "Nombre de cas de paludisme",
                "Nombre de cas de paludisme",
                "Nombre de cas de paludisme",
            ],
            "valeur": [145, 89, 34, 162, 101, 45],
            "groupe_age": ["0-5 ans", "0-5 ans", "0-5 ans", "0-5 ans", "0-5 ans", "0-5 ans"],
        }
    )
    dhis2_aggregates.to_parquet(f"{output_dir}/dhis2_aggregates_external.parquet", index=False)

    print(f"Jeu de données externe généré dans {output_dir}/")
    print(f"  - patients_external.parquet : {len(patients)} lignes")
    print(f"  - consultations_external.parquet : {len(consultations)} lignes")
    print(f"  - dhis2_aggregates_external.parquet : {len(dhis2_aggregates)} lignes")


if __name__ == "__main__":
    generate_external_degraded_dataset()
