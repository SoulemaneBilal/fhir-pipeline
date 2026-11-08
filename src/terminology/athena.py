"""Gestionnaire analytique DuckDB et cache local OHDSI Athena (Étape 10 — ADR D-09).

Ce module implémente :
- La normalisation déterministe des termes cliniques (`normalize_clinical_term`).
- Le moteur de requêtage en mémoire `TerminologyDuckDBStore` propulsé par DuckDB sur Parquet.
- La matérialisation hors-ligne ou depuis archive ZIP/CSV des tables `CONCEPT`, `CONCEPT_SYNONYM`
  et `CONCEPT_RELATIONSHIP` dans `data/terminology_cache/` (`fetch_athena_vocabularies`).
- La vérification d'intégrité cryptographique SHA-256 du cache Athena (`validate_athena_cache`).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.terminology.pathologies import DEFAULT_VOCAB_PARQUET_PATH, PRIORITY_PATHOLOGIES_CATALOG
from src.terminology.schemas import AthenaCacheResult

logger = logging.getLogger(__name__)

DEFAULT_ATHENA_CACHE_DIR = Path("data/terminology_cache")
REQUIRED_CACHE_PARQUETS: tuple[str, ...] = (
    "concept.parquet",
    "concept_synonym.parquet",
    "concept_relationship.parquet",
)

# Synonymes cliniques officiels additionnels (libellés terrain togolais / CIM-10 OMS / DHIS2)
ADDITIONAL_CLINICAL_SYNONYMS: dict[str, list[str]] = {
    "B50.9": [
        "Paludisme à Plasmodium falciparum",
        "Paludisme à Plasmodium falciparum sans complication",
        "Paludisme à Plasmodium falciparum, sans précision",
        "Paludisme simple confirmé TDR positif",
        "Accès palustre simple à P. falciparum",
    ],
    "B50.0": [
        "Paludisme grave avec complications cérébrales",
        "Paludisme à Plasmodium falciparum avec complications cérébrales",
        "Neuropaludisme grave",
    ],
    "B54": [
        "Paludisme sans précision",
        "Paludisme",
        "Paludisme présumé non spécifié",
    ],
    "J18.9": [
        "Pneumopathie aiguë sans précision",
        "Pneumopathie, sans précision",
        "Pneumonie aiguë communautaire",
    ],
    "J06.9": [
        "Infection aiguë des voies respiratoires supérieures",
        "Infection respiratoire aiguë",
        "IRA haute sans précision",
    ],
    "A09.0": [
        "Gastro-entérite d'origine infectieuse",
        "Gastro-entérite et colite d'origine infectieuse",
        "Autre gastro-entérite et colite infectieuse",
        "Gastro-entérite aiguë",
        "Diarrhée aiguë infectieuse",
    ],
    "B20": [
        "Maladie par le VIH avec maladies infectieuses et parasitaires",
        "Maladie par le VIH",
    ],
    "B24": [
        "Infection par le virus de l'immunodéficience humaine (VIH)",
        "Maladie par le VIH, sans précision",
    ],
    "A15.0": [
        "Tuberculose pulmonaire confirmée par microscopie",
        "Tuberculose pulmonaire",
        "Tuberculose du poumon, confirmée par examen microscopique de l'expectoration",
    ],
    "I10": [
        "Hypertension artérielle essentielle",
        "Hypertension essentielle (primitive)",
        "Hypertension artérielle",
    ],
    "E11.9": [
        "Diabète de type 2 sans complication",
        "Diabète sucré de type 2 sans complication",
    ],
    "Z34.0": [
        "Surveillance de première grossesse normale (CPN)",
        "Surveillance d'une première grossesse normale (CPN)",
        "Surveillance d'une première grossesse normale",
    ],
    "O80": [
        "Accouchement unique spontané",
        "Accouchement spontané par voie basse",
    ],
    "O82": [
        "Accouchement unique par césarienne",
        "Accouchement par césarienne",
    ],
    "E43": [
        "Malnutrition protéino-énergétique sévère (MAS)",
        "Malnutrition protéino-énergétique grave",
    ],
    "E44.0": [
        "Malnutrition protéino-énergétique modérée (MAM)",
        "Malnutrition protéino-énergétique modérée",
    ],
    "8310-5": [
        "Température corporelle",
    ],
    "8480-6": [
        "Pression artérielle systolique (PAS)",
        "Pression artérielle systolique",
    ],
    "8462-4": [
        "Pression artérielle diastolique (PAD)",
        "Pression artérielle diastolique",
    ],
    "29463-7": [
        "Poids corporel",
    ],
    "56072-2": [
        "Périmètre brachial (PB)",
        "Périmètre brachial (PB / MUAC)",
    ],
    "P01BF01": [
        "Artéméther et luméfantrine (ACT)",
        "Artéméther / Luméfantrine 20/120mg (ACT)",
    ],
    "P01BE03": [
        "Artésunate injectable (paludisme grave)",
        "Artésunate injectable 60mg",
    ],
    "J01CA04": [
        "Amoxicilline",
        "Amoxicilline 500mg gélule",
    ],
    "A07CA": [
        "Sels de réhydratation orale (SRO)",
        "SRO + Zinc",
    ],
    "C08CA01": [
        "Amlodipine",
        "Amlodipine 5mg",
    ],
    "B03AA07": [
        "Sulfate ferreux + acide folique",
        "Fer ferreux et acide folique",
        "Fer + Acide folique",
    ],
    "A10BA02": [
        "Metformine",
        "Metformine 850mg",
    ],
    "J04AK02": [
        "4FDC (RHZE) Antituberculeux combiné",
        "Rifampicine, isoniazide, pyrazinamide et éthambutol (4FDC RHZE)",
        "RHZE 150/75/400/275mg",
    ],
    "J05AR13": [
        "TLD (Ténofovir + Lamivudine + Dolutégravir)",
        "Lamivudine, ténofovir disoproxil et dolutégravir",
        "Ténofovir disoproxil, lamivudine et dolutégravir (TLD)",
        "TLD 300/300/50mg",
    ],
    "V06DX": [
        "Aliment Thérapeutique Prêt à l'Emploi (ATPE / Plumpy'Nut)",
        "Autres nutriments (ATPE / Plumpy'Nut)",
        "Plumpy'Nut",
    ],
    "J07AN01": [
        "Vaccin BCG (Tuberculose)",
        "Vaccin BCG",
        "Vaccin antituberculeux (BCG)",
    ],
    "J07BF02": [
        "Vaccin Poliomyélite Oral (VPO)",
        "Vaccin Polio Oral",
        "Vaccin poliomyélitique oral bivalent (VPO)",
    ],
    "J07CA09": [
        "Vaccin Pentavalent (DTC-HepB-Hib)",
        "Vaccin Pentavalent",
        "Vaccin pentavalent DTC-HepB-Hib",
    ],
    "J07BD53": [
        "Vaccin Rougeole-Rubéole (RR)",
        "Vaccin Rougeole-Rubéole",
        "Vaccin combiné rougeole et rubéole (RR)",
    ],
    "J07BL01": [
        "Vaccin Fièvre Jaune (VAA)",
        "Vaccin Fièvre Jaune",
        "Vaccin contre la fièvre jaune (VAA)",
    ],
}

# Codes PEV ou racines CIM-10 à 3 caractères vers les codes concepts de référence
LOCAL_VACCINE_CODE_TO_ATC: dict[str, str] = {
    "BCG": "J07AN01",
    "VPO": "J07BF02",
    "PENTA": "J07CA09",
    "RR": "J07BD53",
    "VAA": "J07BL01",
}


def normalize_clinical_term(term: str | None) -> str:
    """Normalise un libellé clinique (NFKD sans diacritiques, minuscules, alphanumérique compacté)."""
    if not term or not isinstance(term, str):
        return ""
    decomposed = unicodedata.normalize("NFKD", term)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in without_accents)
    return " ".join(cleaned.lower().split())


def _strip_parenthetical_suffix(label: str) -> str:
    """Supprime les abréviations entre parenthèses en fin de libellé (ex. ' (PAS)')."""
    return re.sub(r"\s*\([^)]*\)\s*", " ", label).strip()


def _compute_sha256(file_path: Path) -> str:
    """Calcule l'empreinte SHA-256 hexadécimale d'un fichier."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class TerminologyDuckDBStore:
    """Moteur analytique en mémoire DuckDB pour l'interrogation rapide des vocabulaires OMOP/FHIR."""

    def __init__(self, vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH) -> None:
        self.vocab_path = Path(vocab_path)
        if not self.vocab_path.exists():
            raise FileNotFoundError(
                f"Fichier Parquet de vocabulaires introuvable : {self.vocab_path}"
            )

        self._conn = duckdb.connect(":memory:")
        parquet_escaped = str(self.vocab_path.resolve()).replace("'", "''")
        self._conn.execute(
            f"CREATE TABLE concepts AS SELECT * FROM read_parquet('{parquet_escaped}')"
        )

        concepts_df = self._conn.execute("SELECT * FROM concepts ORDER BY concept_id ASC").df()
        synonym_rows = self._build_synonym_rows(concepts_df)
        synonyms_df = pd.DataFrame(synonym_rows)
        self._conn.register("synonyms_view", synonyms_df)
        self._conn.execute("CREATE TABLE concept_synonyms AS SELECT * FROM synonyms_view")

    @staticmethod
    def _build_synonym_rows(concepts_df: pd.DataFrame) -> list[dict[str, Any]]:
        """Construit la table normalisée des synonymes français et internationaux."""
        rows: list[dict[str, Any]] = []

        # Collecte des libellés du catalogue de pathologies prioritaires
        catalog_synonyms: dict[str, list[str]] = {}
        for patho in PRIORITY_PATHOLOGIES_CATALOG.values():
            for vocab_key in ("icd10", "snomed", "loinc", "atc"):
                for item in patho.get(vocab_key, []):
                    c_code = str(item.get("code", "")).strip()
                    if c_code:
                        catalog_synonyms.setdefault(c_code, [])
                        for field in ("french_name", "name"):
                            val = str(item.get(field, "")).strip()
                            if val:
                                catalog_synonyms[c_code].append(val)

        for _, row in concepts_df.iterrows():
            c_id = int(row["concept_id"])
            c_code = str(row["concept_code"]).strip()
            dom_id = str(row["domain_id"]).strip()
            voc_id = str(row["vocabulary_id"]).strip()
            fr_name = str(row.get("french_name") or row["concept_name"]).strip()
            en_name = str(row["concept_name"]).strip()

            raw_labels = [
                fr_name,
                en_name,
                _strip_parenthetical_suffix(fr_name),
            ]
            raw_labels.extend(ADDITIONAL_CLINICAL_SYNONYMS.get(c_code, []))
            raw_labels.extend(catalog_synonyms.get(c_code, []))

            seen_norm: set[str] = set()
            for lbl in raw_labels:
                norm_lbl = normalize_clinical_term(lbl)
                if norm_lbl and norm_lbl not in seen_norm:
                    seen_norm.add(norm_lbl)
                    rows.append(
                        {
                            "concept_id": c_id,
                            "concept_code": c_code,
                            "domain_id": dom_id,
                            "vocabulary_id": voc_id,
                            "synonym_name": lbl,
                            "normalized_term": norm_lbl,
                        }
                    )
        return rows

    def query_concepts(
        self,
        domain_id: str | None = None,
        vocabulary_id: str | None = None,
    ) -> pd.DataFrame:
        """Exécute une requête filtrée sur la table `concepts` dans DuckDB."""
        clauses: list[str] = []
        params: list[Any] = []
        if domain_id:
            clauses.append("LOWER(domain_id) = LOWER(?)")
            params.append(domain_id.strip())
        if vocabulary_id:
            clauses.append("UPPER(vocabulary_id) = UPPER(?)")
            params.append(vocabulary_id.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM concepts {where_sql} ORDER BY concept_id ASC"
        return self._conn.execute(sql, params).df()

    def lookup_exact_code(
        self,
        code: str | None,
        vocabulary_id: str | None = None,
        domain_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Recherche déterministe d'un concept par son `concept_code` exact."""
        if not code or not isinstance(code, str):
            return None
        clean_code = code.strip()
        if not clean_code:
            return None

        # Résolution éventuelle d'un code vaccin local PEV (ex. BCG -> J07AN01)
        resolved_code = LOCAL_VACCINE_CODE_TO_ATC.get(clean_code.upper(), clean_code)

        clauses = ["UPPER(TRIM(concept_code)) = UPPER(?)"]
        params: list[Any] = [resolved_code]
        if vocabulary_id:
            clauses.append("UPPER(TRIM(vocabulary_id)) = UPPER(?)")
            params.append(vocabulary_id.strip())

        # Ordre de priorité : domaine correspondant en premier si précisé, puis vocabulaire pivot
        order_sql = """
            ORDER BY
                CASE WHEN ? IS NOT NULL AND LOWER(domain_id) = LOWER(?) THEN 0 ELSE 1 END,
                CASE vocabulary_id
                    WHEN 'ICD10' THEN 1
                    WHEN 'LOINC' THEN 2
                    WHEN 'ATC' THEN 3
                    WHEN 'SNOMED' THEN 4
                    ELSE 5
                END,
                concept_id ASC
            LIMIT 1
        """
        sql = f"SELECT * FROM concepts WHERE {' AND '.join(clauses)} {order_sql}"
        df = self._conn.execute(sql, [*params, domain_id, domain_id]).df()
        if not df.empty:
            record = df.iloc[0].to_dict()
            return self._clean_record(record)

        # Support des codes CIM-10 catérogiels à 3 caractères (ex: A09 -> A09.0 en base)
        if len(clean_code) == 3 and "." not in clean_code:
            sub_code = f"{clean_code}.0"
            sub_clauses = ["UPPER(TRIM(concept_code)) = UPPER(?)"]
            sub_params: list[Any] = [sub_code]
            if vocabulary_id:
                sub_clauses.append("UPPER(TRIM(vocabulary_id)) = UPPER(?)")
                sub_params.append(vocabulary_id.strip())
            sub_sql = f"SELECT * FROM concepts WHERE {' AND '.join(sub_clauses)} LIMIT 1"
            sub_df = self._conn.execute(sub_sql, sub_params).df()
            if not sub_df.empty:
                record = self._clean_record(sub_df.iloc[0].to_dict())
                record["concept_code"] = clean_code.upper()
                return record

        return None

    def lookup_exact_term(
        self,
        term: str | None,
        domain_id: str | None = None,
        vocabulary_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Recherche déterministe d'un concept par terme français ou synonyme normalisé."""
        norm_term = normalize_clinical_term(term)
        if not norm_term:
            return None

        clauses = ["s.normalized_term = ?"]
        params: list[Any] = [norm_term]
        if vocabulary_id:
            clauses.append("UPPER(c.vocabulary_id) = UPPER(?)")
            params.append(vocabulary_id.strip())

        # Si domain_id == 'Condition', autoriser aussi les concepts CIM-10 classés Observation/Procedure (ex. Z34.0, O80, O82)
        if domain_id:
            dom_clean = domain_id.strip()
            if dom_clean.lower() == "condition":
                clauses.append(
                    "(LOWER(c.domain_id) = 'condition' OR (c.vocabulary_id = 'ICD10' AND c.domain_id IN ('Observation', 'Procedure')))"
                )
            else:
                clauses.append("LOWER(c.domain_id) = LOWER(?)")
                params.append(dom_clean)

        sql = f"""
            SELECT c.*
            FROM concept_synonyms s
            JOIN concepts c ON c.concept_id = s.concept_id
            WHERE {" AND ".join(clauses)}
            ORDER BY
                CASE c.vocabulary_id
                    WHEN 'ICD10' THEN 1
                    WHEN 'LOINC' THEN 2
                    WHEN 'ATC' THEN 3
                    WHEN 'SNOMED' THEN 4
                    ELSE 5
                END,
                c.concept_id ASC
            LIMIT 1
        """
        df = self._conn.execute(sql, params).df()
        if df.empty:
            return None
        return self._clean_record(df.iloc[0].to_dict())

    def get_domain_candidates(self, domain_id: str | None = None) -> list[dict[str, Any]]:
        """Récupère la liste des concepts candidats d'un domaine pour l'alignement RapidFuzz."""
        if domain_id:
            dom_clean = domain_id.strip()
            if dom_clean.lower() == "condition":
                sql = """
                    SELECT * FROM concepts
                    WHERE LOWER(domain_id) = 'condition'
                       OR (vocabulary_id = 'ICD10' AND domain_id IN ('Observation', 'Procedure'))
                    ORDER BY
                        CASE vocabulary_id
                            WHEN 'ICD10' THEN 1
                            WHEN 'SNOMED' THEN 2
                            ELSE 3
                        END,
                        concept_id ASC
                """
                df = self._conn.execute(sql).df()
            else:
                sql = """
                    SELECT * FROM concepts
                    WHERE LOWER(domain_id) = LOWER(?)
                    ORDER BY
                        CASE vocabulary_id
                            WHEN 'LOINC' THEN 1
                            WHEN 'ATC' THEN 2
                            WHEN 'ICD10' THEN 3
                            WHEN 'SNOMED' THEN 4
                            ELSE 5
                        END,
                        concept_id ASC
                """
                df = self._conn.execute(sql, [dom_clean]).df()
        else:
            df = self._conn.execute("SELECT * FROM concepts ORDER BY concept_id ASC").df()

        return [self._clean_record(row.to_dict()) for _, row in df.iterrows()]

    @staticmethod
    def _clean_record(raw: dict[str, Any]) -> dict[str, Any]:
        """Nettoie les valeurs NaN pandas en None et force les entiers Python."""
        cleaned: dict[str, Any] = {}
        for k, v in raw.items():
            if pd.isna(v):
                cleaned[k] = None
            elif k in ("concept_id", "standard_concept_id"):
                cleaned[k] = int(v)
            else:
                cleaned[k] = v
        return cleaned


def _load_concepts_from_archive(archive_path: Path) -> pd.DataFrame:
    """Charge une table CONCEPT depuis une archive ZIP Athena ou un fichier CSV/TSV."""
    if archive_path.is_dir():
        csv_candidates = list(archive_path.glob("CONCEPT*.csv")) + list(
            archive_path.glob("concept*.csv")
        )
        if not csv_candidates:
            raise FileNotFoundError(
                f"Aucun fichier CONCEPT.csv trouvé dans le répertoire : {archive_path}"
            )
        return pd.read_csv(csv_candidates[0], sep="\t")

    if zipfile.is_zipfile(archive_path):
        with zipfile.ZipFile(archive_path, "r") as zf:
            names = zf.namelist()
            concept_Entry = next(
                (n for n in names if Path(n).name.upper().startswith("CONCEPT")),
                None,
            )
            if concept_Entry is None:
                raise FileNotFoundError(
                    f"Aucune entrée CONCEPT.csv trouvée dans l'archive ZIP : {archive_path}"
                )
            raw_bytes = zf.read(concept_Entry)
            text = raw_bytes.decode("utf-8")
            sep = "\t" if "\t" in text.splitlines()[0] else ","
            return pd.read_csv(io.StringIO(text), sep=sep)

    if archive_path.suffix.lower() in (".parquet", ".pq"):
        return pd.read_parquet(archive_path)

    text = archive_path.read_text(encoding="utf-8")
    sep = "\t" if "\t" in text.splitlines()[0] else ","
    return pd.read_csv(io.StringIO(text), sep=sep)


def _build_synonym_table_from_concepts(concepts_df: pd.DataFrame) -> pd.DataFrame:
    """Construit la table OMOP `CONCEPT_SYNONYM` (FR=4180190, EN=4180186) depuis `CONCEPT`."""
    rows: list[dict[str, Any]] = []
    for _, r in concepts_df.iterrows():
        c_id = int(r["concept_id"])
        en_name = str(r.get("concept_name") or "").strip()
        fr_name = str(r.get("french_name") or en_name).strip()
        rows.append(
            {
                "concept_id": c_id,
                "concept_synonym_name": fr_name,
                "language_concept_id": 4180190,  # French language concept
            }
        )
        rows.append(
            {
                "concept_id": c_id,
                "concept_synonym_name": en_name,
                "language_concept_id": 4180186,  # English language concept
            }
        )
    return pd.DataFrame(rows)


def _build_relationship_table_from_concepts(concepts_df: pd.DataFrame) -> pd.DataFrame:
    """Construit la table OMOP `CONCEPT_RELATIONSHIP` ('Maps to') depuis `CONCEPT`."""
    rows: list[dict[str, Any]] = []
    for _, r in concepts_df.iterrows():
        c_id = int(r["concept_id"])
        std_val = r.get("standard_concept_id")
        std_id = int(std_val) if pd.notna(std_val) else c_id
        rows.append(
            {
                "concept_id_1": c_id,
                "concept_id_2": std_id,
                "relationship_id": "Maps to",
                "valid_start_date": str(r.get("valid_start_date") or "1970-01-01"),
                "valid_end_date": str(r.get("valid_end_date") or "2099-12-31"),
                "invalid_reason": None,
            }
        )
    return pd.DataFrame(rows)


def fetch_athena_vocabularies(
    cache_dir: Path | str = DEFAULT_ATHENA_CACHE_DIR,
    vocab_path: Path | str = DEFAULT_VOCAB_PARQUET_PATH,
    archive_path: Path | str | None = None,
    source_url: str | None = None,
    dry_run: bool = False,
) -> AthenaCacheResult:
    """Matérialise localement les tables terminologiques OHDSI Athena dans `cache_dir` (ADR D-09).

    Supporte :
    1. L'extraction depuis une archive locale ZIP/CSV Athena (`archive_path`).
    2. Le mode hors-ligne souverain depuis `terminology/sample_vocabularies.parquet` (`vocab_path`).
    """
    target_dir = Path(cache_dir)
    manifest_path = target_dir / "athena_cache_manifest.json"

    if archive_path is not None and Path(archive_path).exists():
        mode = "local_archive"
        concepts_df = _load_concepts_from_archive(Path(archive_path))
    else:
        mode = "offline_mock"
        v_path = Path(vocab_path)
        if not v_path.exists():
            raise FileNotFoundError(
                f"Fichier mock de vocabulaires introuvable pour le cache Athena : {v_path}"
            )
        concepts_df = pd.read_parquet(v_path)

    concepts_df = concepts_df.sort_values("concept_id").reset_index(drop=True)
    synonyms_df = _build_synonym_table_from_concepts(concepts_df)
    relationships_df = _build_relationship_table_from_concepts(concepts_df)

    tables_written = {
        "concept": len(concepts_df),
        "concept_synonym": len(synonyms_df),
        "concept_relationship": len(relationships_df),
    }

    if dry_run:
        logger.info(
            "Simulation fetch-athena (dry_run=True, mode=%s) : %d concepts prêts.",
            mode,
            len(concepts_df),
        )
        return AthenaCacheResult(
            cache_dir=target_dir,
            mode=mode,
            tables_written=tables_written,
            manifest_path=manifest_path,
            total_concepts=len(concepts_df),
            dry_run=True,
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    file_datasets = {
        "concept.parquet": concepts_df,
        "concept_synonym.parquet": synonyms_df,
        "concept_relationship.parquet": relationships_df,
    }

    files_manifest: dict[str, dict[str, Any]] = {}
    sha256_map: dict[str, str] = {}

    for fname, df in file_datasets.items():
        fpath = target_dir / fname
        table = pa.Table.from_pandas(df, preserve_index=False)
        pq.write_table(table, fpath, compression="snappy")
        file_sha = _compute_sha256(fpath)
        files_manifest[fname] = {
            "rows": len(df),
            "size_bytes": fpath.stat().st_size,
            "sha256": file_sha,
        }
        sha256_map[fname] = file_sha

    manifest_payload = {
        "schema_version": "1.0.0",
        "adr_reference": "ADR-D-09",
        "mode": mode,
        "source_url": source_url,
        "total_concepts": len(concepts_df),
        "tables_written": tables_written,
        "files": files_manifest,
        "sha256": sha256_map,
    }
    manifest_path.write_text(
        json.dumps(manifest_payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    logger.info(
        "Cache Athena matérialisé dans %s (%d concepts, mode=%s).",
        target_dir,
        len(concepts_df),
        mode,
    )
    return AthenaCacheResult(
        cache_dir=target_dir,
        mode=mode,
        tables_written=tables_written,
        manifest_path=manifest_path,
        total_concepts=len(concepts_df),
        dry_run=False,
    )


def validate_athena_cache(cache_dir: Path | str = DEFAULT_ATHENA_CACHE_DIR) -> list[str]:
    """Vérifie l'existence, la lisibilité Parquet et les empreintes SHA-256 du cache Athena."""
    target_dir = Path(cache_dir)
    errors: list[str] = []

    if not target_dir.exists() or not target_dir.is_dir():
        return [f"Le répertoire de cache Athena n'existe pas : {target_dir}"]

    manifest_path = target_dir / "athena_cache_manifest.json"
    if not manifest_path.exists():
        errors.append(f"Manifeste du cache Athena introuvable : {manifest_path}")
        return errors

    try:
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"Manifeste JSON Athena illisible ({manifest_path}) : {exc}"]

    files_meta = manifest_data.get("files", {})
    sha256_meta = manifest_data.get("sha256", {})

    for fname in REQUIRED_CACHE_PARQUETS:
        fpath = target_dir / fname
        if not fpath.exists():
            errors.append(f"Fichier Parquet Athena manquant : {fpath}")
            continue

        try:
            df = pd.read_parquet(fpath)
            if df.empty:
                errors.append(f"Table Parquet Athena vide : {fpath}")
        except Exception as exc:
            errors.append(f"Fichier Parquet Athena corrompu ou illisible ({fpath}) : {exc}")
            continue

        actual_sha = _compute_sha256(fpath)
        expected_sha = None
        if isinstance(files_meta, dict) and fname in files_meta:
            expected_sha = files_meta[fname].get("sha256")
        elif isinstance(sha256_meta, dict) and fname in sha256_meta:
            expected_sha = sha256_meta[fname]

        if expected_sha and actual_sha != expected_sha:
            errors.append(
                f"Empreinte SHA-256 invalide pour {fname} : "
                f"attendu={expected_sha}, observé={actual_sha}"
            )

    return errors
