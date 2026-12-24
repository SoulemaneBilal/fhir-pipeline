"""Moteur de publication HTML du Guide d'Implémentation FHIR Togo.

Orchestre l'HL7 IG Publisher (conteneurisé via Docker ou via JAR Java en mode hors-ligne
`-tx n/a`), et fournit un générateur de site HTML statique autonome via Jinja2 à partir des
artefacts compilés dans `ig/fsh-generated/resources/` pour les environnements hors-ligne.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, select_autoescape

logger = logging.getLogger(__name__)

DEFAULT_PUBLISHER_IMAGE: str = "hl7fhir/ig-publisher-base:latest"
DEFAULT_IG_DIR: Path = Path("ig")
DEFAULT_OUTPUT_DIR: Path = Path("ig/output")


@dataclass
class PublishResult:
    """Résultat structuré d'une publication du Guide d'Implémentation.

    Attributes:
        success: Indique si la publication s'est terminée avec succès.
        output_dir: Répertoire contenant le site HTML publié.
        log: Journal d'exécution de la publication.
        generated_pages: Liste triée des pages HTML générées dans `output_dir`.
    """

    success: bool
    output_dir: Path
    log: str
    generated_pages: list[Path] = field(default_factory=list)


def is_ig_publisher_available(
    use_docker: bool = True,
    publisher_image: str = DEFAULT_PUBLISHER_IMAGE,
    publisher_jar: Path | None = None,
    ig_dir: Path = DEFAULT_IG_DIR,
) -> bool:
    """Vérifie si l'HL7 IG Publisher (image Docker ou JAR Java local) est disponible.

    Args:
        use_docker: Si True, inspecte la présence locale de l'image Docker IG Publisher.
        publisher_image: Nom de l'image Docker HL7 IG Publisher.
        publisher_jar: Chemin explicite vers `publisher.jar` si en mode local.
        ig_dir: Répertoire de l'IG permettant de rechercher `input-cache/publisher.jar`.

    Returns:
        True si le runtime HL7 IG Publisher est prêt localement, False sinon.
    """
    if use_docker:
        if not shutil.which("docker"):
            return False
        probe = subprocess.run(
            ["docker", "image", "inspect", publisher_image],
            capture_output=True,
            text=True,
            check=False,
        )
        return probe.returncode == 0

    jar_path = publisher_jar or (ig_dir / "input-cache" / "publisher.jar")
    return bool(shutil.which("java") and jar_path.exists())


def _build_publisher_command(
    ig_dir: Path,
    use_docker: bool,
    publisher_image: str,
    publisher_jar: Path | None,
    fhir_cache_dir: Path,
) -> list[str]:
    """Construit la commande d'invocation de l'HL7 IG Publisher en mode hors-ligne."""
    if use_docker:
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        gid = os.getgid() if hasattr(os, "getgid") else 1000
        cmd: list[str] = [
            "docker",
            "run",
            "--rm",
            "--user",
            f"{uid}:{gid}",
            "-e",
            "HOME=/fhir-home",
            "-v",
            f"{ig_dir.resolve()}:/workspace",
        ]
        if fhir_cache_dir.exists():
            cmd.extend(["-v", f"{fhir_cache_dir.resolve()}:/fhir-home/.fhir"])
        cmd.extend(
            [
                "-w",
                "/workspace",
                publisher_image,
                "java",
                "-jar",
                "/opt/ig-publisher/publisher.jar",
                "-ig",
                "ig.ini",
                "-tx",
                "n/a",
            ]
        )
        return cmd

    jar_path = publisher_jar or (ig_dir / "input-cache" / "publisher.jar")
    return [
        "java",
        "-jar",
        str(jar_path),
        "-ig",
        str((ig_dir / "ig.ini").resolve()),
        "-tx",
        "n/a",
    ]


def publish_ig(
    ig_dir: Path = DEFAULT_IG_DIR,
    output_dir: Path | None = None,
    use_docker: bool = True,
    publisher_image: str = DEFAULT_PUBLISHER_IMAGE,
    publisher_jar: Path | None = None,
    fhir_cache_dir: Path | None = None,
    timeout: int = 600,
) -> PublishResult:
    """Publie le Guide d'Implémentation FHIR Togo via l'HL7 IG Publisher.

    Args:
        ig_dir: Répertoire racine de l'IG contenant `ig.ini` et `fsh-generated/`.
        output_dir: Répertoire de sortie du site HTML (défaut `ig_dir / "output"`).
        use_docker: Si True, exécute l'IG Publisher dans Docker.
        publisher_image: Image Docker de l'IG Publisher.
        publisher_jar: Chemin vers `publisher.jar` pour exécution Java locale.
        fhir_cache_dir: Répertoire du cache local de paquets FHIR (défaut `~/.fhir`).
        timeout: Délai maximal en secondes.

    Returns:
        Instance de `PublishResult`.

    Raises:
        FileNotFoundError: Si le répertoire `ig_dir` n'existe pas.
    """
    ig_path = Path(ig_dir)
    if not ig_path.exists():
        raise FileNotFoundError(f"Répertoire IG introuvable : {ig_path}")

    target_output = Path(output_dir) if output_dir is not None else (ig_path / "output")
    target_output.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(fhir_cache_dir) if fhir_cache_dir is not None else (Path.home() / ".fhir")

    cmd = _build_publisher_command(
        ig_dir=ig_path,
        use_docker=use_docker,
        publisher_image=publisher_image,
        publisher_jar=publisher_jar,
        fhir_cache_dir=cache_dir,
    )
    logger.info("Exécution IG Publisher : %s", " ".join(cmd))

    try:
        completed = subprocess.run(
            cmd,
            cwd=None if use_docker else str(ig_path.resolve()),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        msg = f"Exécutable introuvable pour l'IG Publisher : {exc}"
        logger.error(msg)
        return PublishResult(success=False, output_dir=target_output, log=msg)
    except subprocess.TimeoutExpired as exc:
        msg = f"Expiration du délai de publication IG ({timeout}s) : {exc}"
        logger.error(msg)
        return PublishResult(success=False, output_dir=target_output, log=msg)

    combined_log = "\n".join(
        part for part in (completed.stdout or "", completed.stderr or "") if part.strip()
    )
    pages = sorted(target_output.glob("*.html"))

    return PublishResult(
        success=completed.returncode == 0,
        output_dir=target_output,
        log=combined_log,
        generated_pages=pages,
    )


_INDEX_TEMPLATE = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <title>{{ title }} ({{ version }})</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 960px; margin: 2rem auto; padding: 0 1rem; color: #1f2937; line-height: 1.6; }
    header { border-bottom: 3px solid #006a4e; padding-bottom: 1rem; margin-bottom: 1.5rem; }
    nav a { margin-right: 1rem; color: #006a4e; font-weight: 600; text-decoration: none; }
    .meta { background: #f3f4f6; padding: 1rem; border-radius: 6px; margin-bottom: 1.5rem; }
    .badge { display: inline-block; background: #006a4e; color: #fff; padding: 0.15rem 0.5rem; border-radius: 4px; font-size: 0.85rem; }
    pre { background: #f9fafb; border: 1px solid #e5e7eb; padding: 1rem; overflow-x: auto; white-space: pre-wrap; }
  </style>
</head>
<body>
  <header>
    <h1>{{ title }}</h1>
    <p><span class="badge">FHIR {{ fhir_version }}</span> Package <code>{{ package_id }}</code> Version <strong>{{ version }}</strong></p>
    <nav>
      <a href="index.html">Accueil</a>
      <a href="artifacts.html">Artefacts ({{ total_artifacts }})</a>
    </nav>
  </header>
  <section class="meta">
    <p><strong>URI Canonique :</strong> <code>{{ canonical }}</code></p>
    <p><strong>Éditeur :</strong> {{ publisher }}</p>
    <p><strong>Statut :</strong> {{ status }} | <strong>Licence IG :</strong> <code>{{ license }}</code> | <strong>Mode :</strong> Site statique généré depuis <code>fsh-generated/resources/</code></p>
    <p><strong>Avis éthique :</strong> 100 % des exemples et jeux de données associés à ce Guide d'Implémentation sont algorithmiquement synthétiques (aucune donnée réelle de patient).</p>
  </section>
  <section>
    <h2>Synthèse des artefacts compilés</h2>
    <ul>
      <li>Profils nationaux (<code>StructureDefinition</code>) : <strong>{{ profiles_count }}</strong></li>
      <li>Extensions contextuelles : <strong>{{ extensions_count }}</strong></li>
      <li>CodeSystems : <strong>{{ codesystems_count }}</strong></li>
      <li>ValueSets : <strong>{{ valuesets_count }}</strong></li>
    </ul>
  </section>
  <section>
    <h2>Documentation narrative</h2>
    <pre>{{ narrative }}</pre>
  </section>
</body>
</html>
"""

_ARTIFACTS_TEMPLATE = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <title>Artefacts {{ title }}</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 1080px; margin: 2rem auto; padding: 0 1rem; color: #1f2937; }
    header { border-bottom: 3px solid #006a4e; padding-bottom: 1rem; margin-bottom: 1.5rem; }
    nav a { margin-right: 1rem; color: #006a4e; font-weight: 600; text-decoration: none; }
    table { width: 100%; border-collapse: collapse; margin-bottom: 2rem; font-size: 0.92rem; }
    th, td { border: 1px solid #d1d5db; padding: 0.5rem 0.75rem; text-align: left; }
    th { background: #f3f4f6; }
    code { font-size: 0.85rem; }
  </style>
</head>
<body>
  <header>
    <h1>Catalogue des artefacts {{ title }}</h1>
    <nav>
      <a href="index.html">Accueil</a>
      <a href="artifacts.html">Artefacts ({{ artifacts|length }})</a>
    </nav>
  </header>
  <table>
    <thead>
      <tr>
        <th>Type</th>
        <th>Identifiant</th>
        <th>Titre / Nom</th>
        <th>URL Canonique</th>
        <th>Définition JSON</th>
      </tr>
    </thead>
    <tbody>
      {% for item in artifacts %}
      <tr>
        <td><code>{{ item.resource_type }}</code></td>
        <td><code>{{ item.id }}</code></td>
        <td>{{ item.title }}</td>
        <td><code>{{ item.url }}</code></td>
        <td><a href="{{ item.json_href }}"><code>{{ item.filename }}</code></a></td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</body>
</html>
"""


def generate_offline_ig_site(
    ig_dir: Path = DEFAULT_IG_DIR,
    output_dir: Path | None = None,
) -> PublishResult:
    """Génère un site HTML statique déterministe hors-ligne à partir des artefacts compilés.

    Utilisé comme repli transparent lorsque l'image Docker ou le JAR HL7 IG Publisher
    n'est pas installé localement.

    Args:
        ig_dir: Répertoire racine de l'IG (`ig/` par défaut).
        output_dir: Répertoire cible pour les pages HTML générées (`ig/output` par défaut).

    Returns:
        Instance de `PublishResult` listant les pages HTML générées (`index.html`, `artifacts.html`).
    """
    ig_path = Path(ig_dir)
    target_output = Path(output_dir) if output_dir is not None else (ig_path / "output")
    target_output.mkdir(parents=True, exist_ok=True)

    config: dict[str, Any] = {}
    sushi_cfg = ig_path / "sushi-config.yaml"
    if sushi_cfg.exists():
        loaded = yaml.safe_load(sushi_cfg.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            config = loaded

    publisher_cfg = config.get("publisher", "MSHP Togo")
    publisher_name = (
        publisher_cfg.get("name", "MSHP Togo")
        if isinstance(publisher_cfg, dict)
        else str(publisher_cfg)
    )

    narrative_path = ig_path / "input" / "pagecontent" / "index.md"
    narrative = (
        narrative_path.read_text(encoding="utf-8")
        if narrative_path.exists()
        else "Guide d'Implémentation FHIR Togo (R4)."
    )

    artifacts: list[dict[str, str]] = []
    profiles_count = 0
    extensions_count = 0
    codesystems_count = 0
    valuesets_count = 0

    resources_dir = ig_path / "fsh-generated" / "resources"
    published_resources_dir = target_output / "resources"
    published_resources_dir.mkdir(parents=True, exist_ok=True)
    if resources_dir.exists():
        for json_file in sorted(resources_dir.glob("*.json")):
            try:
                raw_json = json_file.read_text(encoding="utf-8")
                data = json.loads(raw_json)
            except (OSError, json.JSONDecodeError):
                continue
            (published_resources_dir / json_file.name).write_text(raw_json, encoding="utf-8")
            res_type = str(data.get("resourceType", "Unknown"))
            if res_type == "StructureDefinition":
                if data.get("type") == "Extension":
                    extensions_count += 1
                else:
                    profiles_count += 1
            elif res_type == "CodeSystem":
                codesystems_count += 1
            elif res_type == "ValueSet":
                valuesets_count += 1
            artifacts.append(
                {
                    "resource_type": res_type,
                    "id": str(data.get("id", json_file.stem)),
                    "title": str(data.get("title") or data.get("name") or json_file.stem),
                    "url": str(data.get("url", "")),
                    "filename": json_file.name,
                    "json_href": f"resources/{json_file.name}",
                }
            )

    pkg_json = ig_path / "fsh-generated" / "package.json"
    if pkg_json.exists():
        (target_output / "package.json").write_text(
            pkg_json.read_text(encoding="utf-8"), encoding="utf-8"
        )
    else:
        npm_manifest = {
            "name": str(config.get("id", "togo.fhir.ig")),
            "version": str(config.get("version", "1.0.0")),
            "canonical": str(config.get("canonical", "http://interop-sante.gouv.tg/fhir")),
            "fhirVersions": [str(config.get("fhirVersion", "4.0.1"))],
            "type": "fhir.ig",
            "title": str(config.get("title", "Guide d'Implémentation FHIR Togo")),
            "license": str(config.get("license", "CC0-1.0")),
            "author": publisher_name,
        }
        (target_output / "package.json").write_text(
            json.dumps(npm_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    (target_output / ".nojekyll").write_text("", encoding="utf-8")

    env = Environment(autoescape=select_autoescape(["html"]))
    index_html = env.from_string(_INDEX_TEMPLATE).render(
        title=str(config.get("title", "Guide d'Implémentation FHIR Togo")),
        version=str(config.get("version", "1.0.0")),
        fhir_version=str(config.get("fhirVersion", "4.0.1")),
        package_id=str(config.get("id", "togo.fhir.ig")),
        canonical=str(config.get("canonical", "http://interop-sante.gouv.tg/fhir")),
        publisher=publisher_name,
        status=str(config.get("status", "active")),
        license=str(config.get("license", "CC0-1.0")),
        total_artifacts=len(artifacts),
        profiles_count=profiles_count,
        extensions_count=extensions_count,
        codesystems_count=codesystems_count,
        valuesets_count=valuesets_count,
        narrative=narrative,
    )
    artifacts_html = env.from_string(_ARTIFACTS_TEMPLATE).render(
        title=str(config.get("title", "Guide d'Implémentation FHIR Togo")),
        artifacts=artifacts,
    )

    index_file = target_output / "index.html"
    artifacts_file = target_output / "artifacts.html"
    index_file.write_text(index_html, encoding="utf-8")
    artifacts_file.write_text(artifacts_html, encoding="utf-8")

    generated_pages = [artifacts_file, index_file]
    log_msg = (
        f"Mode hors-ligne (site statique Jinja2 généré dans {target_output} ; "
        f"{len(artifacts)} artefacts documentés, {len(generated_pages)} pages HTML). "
        "IG Publisher HL7 non invoqué."
    )
    logger.info(log_msg)

    return PublishResult(
        success=True,
        output_dir=target_output,
        log=log_msg,
        generated_pages=sorted(generated_pages),
    )
