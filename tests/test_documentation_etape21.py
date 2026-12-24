"""Tests automatisés de conformité documentaire, licences et publication (Étape 21).

Vérifie mécaniquement les critères de l'Étape 21 de technique.md :
1. Licences distinctes pour le code (Apache-2.0, aligné pyproject.toml) et les données (CC BY 4.0)
   avec déclaration explicite bilingue sur les données 100 % synthétiques.
2. README.md bilingue (français d'abord, anglais ensuite) avec schéma d'architecture Mermaid,
   résultats chiffrés réels et démarrage en une commande.
3. Exactitude exécutable de 100 % des commandes CLI documentées dans README.md et docs/{fr,en}/
   (garantie qu'une personne extérieure reproduit le pipeline en suivant uniquement le README).
4. Exhaustivité et parité bilingue de la documentation des règles de mapping (docs/fr et docs/en).
5. Validité du workflow GitHub Pages (.github/workflows/publish-ig.yml) et du site statique IG
   enrichi avec les artefacts JSON téléchargeables et .nojekyll.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml
from typer.testing import CliRunner

from src.cli import app
from src.ig.publisher import generate_offline_ig_site

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_distinct_code_and_data_licenses_and_synthetic_notice() -> None:
    """Vérifie la séparation des licences Code vs Données et l'attestation synthétique."""
    code_license = PROJECT_ROOT / "LICENSE"
    data_license = PROJECT_ROOT / "LICENSE-DATA"
    pyproject_path = PROJECT_ROOT / "pyproject.toml"

    assert code_license.is_file(), "Fichier LICENSE manquant à la racine"
    assert data_license.is_file(), "Fichier LICENSE-DATA manquant à la racine"

    code_text = code_license.read_text(encoding="utf-8")
    assert "Apache License" in code_text
    assert "Version 2.0" in code_text

    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    assert pyproject["project"]["license"]["text"] == "Apache-2.0"

    data_text = data_license.read_text(encoding="utf-8")
    assert "Creative Commons Attribution 4.0 International" in data_text
    assert "CC BY 4.0" in data_text
    assert "CC0-1.0" in data_text
    assert "algorithmiquement synthétiques" in data_text
    assert "algorithmically synthetic" in data_text


def test_bilingual_readme_structure_architecture_and_audited_metrics() -> None:
    """Vérifie l'ordre FR -> EN, le diagramme Mermaid, les métriques et le quickstart 1 commande."""
    readme_text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")

    fr_pos = readme_text.find('<a id="fr"></a>')
    en_pos = readme_text.find('<a id="en"></a>')
    assert fr_pos != -1 and en_pos != -1, "Ancres bilingues #fr et #en requises dans README.md"
    assert fr_pos < en_pos, "Le français doit précéder l'anglais dans README.md (AGENT.md §1)"

    assert "```mermaid" in readme_text
    assert "uv run pipeline report before-after --from-clean" in readme_text
    assert "https://github.com/SoulemaneBilal/fhir-pipeline.git" in readme_text
    assert "algorithmiquement synthétiques" in readme_text
    assert "algorithmically synthetic" in readme_text
    assert "(LICENSE)" in readme_text
    assert "(LICENSE-DATA)" in readme_text

    for expected_metric in ("99,21 %", "99,45 %", "3 363", "7 830", "89,69 %", "85,55 %"):
        assert expected_metric in readme_text, (
            f"Métrique FR manquante dans README: {expected_metric}"
        )
    for expected_en_metric in ("99.21%", "99.45%", "3,363", "7,830", "89.69%", "85.55%"):
        assert expected_en_metric in readme_text, (
            f"Métrique EN manquante dans README: {expected_en_metric}"
        )


def test_all_documented_cli_commands_resolve_in_typer_app() -> None:
    """Prouve que 100 % des sous-commandes CLI citées dans README et les guides existent réellement."""
    doc_files = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "docs" / "fr" / "guide_reproduction.md",
        PROJECT_ROOT / "docs" / "en" / "reproduction_guide.md",
    ]
    cmd_pattern = re.compile(r"uv run pipeline ([a-z][a-z0-9-]*)(?:\s+([a-z][a-z0-9-]*))?")

    discovered: set[tuple[str, ...]] = set()
    for doc_path in doc_files:
        text = doc_path.read_text(encoding="utf-8")
        for match in cmd_pattern.finditer(text):
            grp, sub = match.group(1), match.group(2)
            if sub:
                discovered.add((grp, sub))
            else:
                discovered.add((grp,))

    assert len(discovered) >= 20, f"Nombre inattendu de commandes documentées : {len(discovered)}"

    runner = CliRunner()
    for cmd_tokens in sorted(discovered):
        res = runner.invoke(app, [*cmd_tokens, "--help"])
        assert res.exit_code == 0, (
            f"Commande documentée invalide 'pipeline {' '.join(cmd_tokens)}' : {res.output}"
        )


def test_bilingual_mapping_rules_and_reproduction_guides_completeness() -> None:
    """Vérifie la couverture exhaustive des règles de nettoyage et de mapping en FR et EN."""
    fr_map = PROJECT_ROOT / "docs" / "fr" / "regles_mapping.md"
    en_map = PROJECT_ROOT / "docs" / "en" / "mapping_rules.md"
    fr_rep = PROJECT_ROOT / "docs" / "fr" / "guide_reproduction.md"
    en_rep = PROJECT_ROOT / "docs" / "en" / "reproduction_guide.md"

    for path in (fr_map, en_map, fr_rep, en_rep):
        assert path.is_file(), f"Document bilingue manquant : {path}"
        assert len(path.read_text(encoding="utf-8")) > 2500

    assert not (PROJECT_ROOT / "docs" / "fr" / ".gitkeep").exists()
    assert not (PROJECT_ROOT / "docs" / "en" / ".gitkeep").exists()

    cleaning_cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "cleaning_rules.yaml").read_text(encoding="utf-8")
    )
    rule_ids = [r["rule_id"] for r in cleaning_cfg["rules"]]
    assert len(rule_ids) == 10

    togo_profiles = [
        "togo-organization",
        "togo-location",
        "togo-patient",
        "togo-encounter",
        "togo-condition",
        "togo-observation",
        "togo-procedure",
        "togo-medication-request",
        "togo-immunization",
    ]
    omop_tables = [
        "PERSON",
        "OBSERVATION_PERIOD",
        "VISIT_OCCURRENCE",
        "CONDITION_OCCURRENCE",
        "MEASUREMENT",
        "OBSERVATION",
        "DRUG_EXPOSURE",
        "PROCEDURE_OCCURRENCE",
    ]

    for doc_text in (
        fr_map.read_text(encoding="utf-8"),
        en_map.read_text(encoding="utf-8"),
    ):
        for rid in rule_ids:
            assert rid in doc_text, f"Règle {rid} absente de la documentation mapping"
        for prof in togo_profiles:
            assert prof in doc_text, f"Profil FHIR {prof} absent de la documentation mapping"
        for tbl in omop_tables:
            assert tbl in doc_text, f"Table OMOP {tbl} absente de la documentation mapping"
        assert "85354-9" in doc_text
        assert "INV-04" in doc_text
        assert "HMAC-SHA256" in doc_text


def test_github_pages_ig_workflow_and_static_site_json_artifacts(tmp_path: Path) -> None:
    """Vérifie le workflow GitHub Pages et l'export statique HTML + 37 JSON de l'IG Togo."""
    wf_path = PROJECT_ROOT / ".github" / "workflows" / "publish-ig.yml"
    assert wf_path.is_file(), "Workflow GitHub Pages publish-ig.yml manquant"

    wf_raw = wf_path.read_text(encoding="utf-8")
    wf = yaml.safe_load(wf_raw)
    assert wf["permissions"]["pages"] == "write"
    assert wf["permissions"]["id-token"] == "write"
    assert "actions/configure-pages@v5" in wf_raw
    assert "actions/upload-pages-artifact@v3" in wf_raw
    assert "actions/deploy-pages@v4" in wf_raw
    assert "pipeline ig build --docker" in wf_raw
    assert "pipeline ig publish" in wf_raw

    out_dir = tmp_path / "ig_pages"
    res = generate_offline_ig_site(ig_dir=PROJECT_ROOT / "ig", output_dir=out_dir)
    assert res.success is True
    assert (out_dir / ".nojekyll").is_file()
    assert (out_dir / "index.html").is_file()
    assert (out_dir / "artifacts.html").is_file()
    assert (out_dir / "package.json").is_file()

    exported_jsons = list((out_dir / "resources").glob("*.json"))
    assert len(exported_jsons) >= 37
    artifacts_html = (out_dir / "artifacts.html").read_text(encoding="utf-8")
    assert "resources/StructureDefinition-togo-patient.json" in artifacts_html
    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "synthétiques" in index_html
