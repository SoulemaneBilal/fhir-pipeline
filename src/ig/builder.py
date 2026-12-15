"""Moteur de compilation FHIR Shorthand (FSH) via SUSHI pour le Guide d'Implémentation Togo.

Implémente l'ADR D-07 : compilation des sources FSH (`ig/input/fsh/`) en artefacts FHIR R4
(`StructureDefinition`, `CodeSystem`, `ValueSet`, `ImplementationGuide`) au sein d'un conteneur
Docker Node.js dédié (`fhir-sushi:latest`) avec montage du cache local de paquets FHIR
(`~/.fhir`), ou via un binaire local `fsh-sushi` lorsque `--no-docker` est demandé.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_SUSHI_IMAGE: str = "fhir-sushi:latest"
DEFAULT_IG_DIR: Path = Path("ig")


@dataclass
class BuildResult:
    """Résultat structuré d'une compilation SUSHI du Guide d'Implémentation.

    Attributes:
        success: Indique si la compilation s'est terminée sans erreur (code retour 0 et 0 erreur).
        errors_count: Nombre total d'erreurs rapportées par SUSHI.
        warnings_count: Nombre total d'avertissements rapportés par SUSHI.
        generated_files: Liste triée des fichiers JSON générés dans `fsh-generated/resources/`.
        log: Sortie combinée (stdout + stderr) de l'exécution SUSHI.
    """

    success: bool
    errors_count: int
    warnings_count: int
    generated_files: list[Path] = field(default_factory=list)
    log: str = ""


def _parse_sushi_counts(log: str, returncode: int) -> tuple[int, int]:
    """Extrait les compteurs d'erreurs et d'avertissements depuis les logs SUSHI.

    Prend en charge le format de synthèse standard de SUSHI (ex: `0 Errors, 0 Warnings`
    ou le tableau récapitulatif `Errors  Warnings`) ainsi que le comptage par préfixe `Error:`.

    Args:
        log: Texte brut des journaux SUSHI.
        returncode: Code de sortie du processus SUSHI.

    Returns:
        Tuple `(errors_count, warnings_count)`.
    """
    errors_count = 0
    warnings_count = 0

    # Format inline : "0 Errors, 1 Warning" ou "2 Errors  0 Warnings"
    inline_err = re.search(r"(\d+)\s+Errors?\b", log, re.IGNORECASE)
    inline_warn = re.search(r"(\d+)\s+Warnings?\b", log, re.IGNORECASE)
    if inline_err:
        errors_count = int(inline_err.group(1))
    if inline_warn:
        warnings_count = int(inline_warn.group(1))

    # Format tableau SUSHI : ligne contenant "Errors" et "Warnings" suivie des chiffres
    if not inline_err:
        table_match = re.search(
            r"Errors\s+Warnings.*?\n[^\d]*(\d+)\s+(\d+)",
            log,
            re.IGNORECASE,
        )
        if table_match:
            errors_count = int(table_match.group(1))
            warnings_count = int(table_match.group(2))

    # Repli sur comptage explicite des lignes préfixées "error" / "Error:"
    if errors_count == 0 and returncode != 0:
        explicit_errors = len(re.findall(r"(?m)^\s*(?:error\b|Error:)", log))
        errors_count = max(1, explicit_errors)

    if warnings_count == 0:
        explicit_warnings = len(re.findall(r"(?m)^\s*(?:warn\b|Warning:)", log))
        warnings_count = explicit_warnings

    return errors_count, warnings_count


def _resolve_local_sushi_command() -> list[str]:
    """Résout la commande SUSHI locale en évitant le binaire GNOME `/usr/bin/sushi`.

    Returns:
        Liste des arguments de commande pour exécuter FHIR Shorthand SUSHI localement.
    """
    fsh_sushi = shutil.which("fsh-sushi")
    if fsh_sushi:
        return [fsh_sushi, "."]

    # Sur Linux/GNOME, /usr/bin/sushi est l'aperçu de fichiers Nautilus : on l'évite explicitement.
    sushi_bin = shutil.which("sushi")
    if sushi_bin and not sushi_bin.startswith("/usr/bin/sushi"):
        return [sushi_bin, "."]

    return ["npx", "--no-install", "fsh-sushi", "."]


def _build_sushi_command(
    ig_dir: Path,
    use_docker: bool,
    docker_image: str,
    fhir_cache_dir: Path,
) -> list[str]:
    """Construit la ligne de commande de compilation SUSHI (Docker ou locale).

    Args:
        ig_dir: Répertoire racine de l'IG contenant `sushi-config.yaml`.
        use_docker: Si True, encapsule l'exécution dans un conteneur Docker éphémère (ADR D-07).
        docker_image: Nom de l'image Docker SUSHI à utiliser.
        fhir_cache_dir: Répertoire local du cache de paquets FHIR (`~/.fhir`).

    Returns:
        Liste d'arguments prête pour `subprocess.run`.
    """
    if not use_docker:
        return _resolve_local_sushi_command()

    uid = os.getuid() if hasattr(os, "getuid") else 1000
    gid = os.getgid() if hasattr(os, "getgid") else 1000
    resolved_ig = ig_dir.resolve()
    resolved_cache = fhir_cache_dir.resolve()

    cmd: list[str] = [
        "docker",
        "run",
        "--rm",
        "--user",
        f"{uid}:{gid}",
        "-e",
        "HOME=/fhir-home",
        "-v",
        f"{resolved_ig}:/workspace",
    ]
    if resolved_cache.exists():
        cmd.extend(["-v", f"{resolved_cache}:/fhir-home/.fhir"])
    cmd.extend(["-w", "/workspace", docker_image, "."])
    return cmd


def is_sushi_runtime_available(
    use_docker: bool = True,
    docker_image: str = DEFAULT_SUSHI_IMAGE,
) -> bool:
    """Vérifie si l'environnement d'exécution SUSHI demandé est disponible sur l'hôte.

    Args:
        use_docker: Vérifie Docker et la présence locale de `docker_image` si True ;
            vérifie la présence locale de `fsh-sushi` sinon.
        docker_image: Tag de l'image Docker SUSHI attendue.

    Returns:
        True si le runtime est prêt à être exécuté, False sinon.
    """
    if use_docker:
        if not shutil.which("docker"):
            return False
        probe = subprocess.run(
            ["docker", "image", "inspect", docker_image],
            capture_output=True,
            text=True,
            check=False,
        )
        return probe.returncode == 0

    if shutil.which("fsh-sushi"):
        return True
    sushi_bin = shutil.which("sushi")
    return bool(sushi_bin and not sushi_bin.startswith("/usr/bin/sushi"))


def _collect_generated_resources(ig_dir: Path) -> list[Path]:
    """Recense les fichiers JSON générés par SUSHI de manière déterministe."""
    resources_dir = ig_dir / "fsh-generated" / "resources"
    if not resources_dir.exists():
        return []
    return sorted(resources_dir.glob("*.json"))


def verify_compiled_artifacts(ig_dir: Path = DEFAULT_IG_DIR) -> BuildResult:
    """Audite l'intégrité JSON des artefacts déjà compilés dans `fsh-generated/resources/`.

    Ne prétend jamais avoir exécuté SUSHI : vérifie uniquement les artefacts existants sur disque.

    Args:
        ig_dir: Répertoire racine du Guide d'Implémentation.

    Returns:
        `BuildResult` synthétisant les artefacts trouvés et toute anomalie JSON détectée.
    """
    generated = _collect_generated_resources(ig_dir)
    if not generated:
        return BuildResult(
            success=False,
            errors_count=1,
            warnings_count=0,
            generated_files=[],
            log=f"Aucun artefact compilé trouvé dans {ig_dir / 'fsh-generated' / 'resources'}.",
        )

    errors: list[str] = []
    for artifact_path in generated:
        try:
            payload = json.loads(artifact_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or "resourceType" not in payload:
                errors.append(f"Artefact sans resourceType : {artifact_path.name}")
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"JSON invalide dans {artifact_path.name} : {exc}")

    summary_log = (
        f"Vérification des artefacts pré-compilés ({len(generated)} fichiers JSON dans "
        f"{ig_dir / 'fsh-generated' / 'resources'}) : {len(errors)} erreur(s)."
    )
    if errors:
        summary_log = f"{summary_log}\n" + "\n".join(errors)

    return BuildResult(
        success=len(errors) == 0,
        errors_count=len(errors),
        warnings_count=0,
        generated_files=generated,
        log=summary_log,
    )


def build_ig(
    ig_dir: Path = DEFAULT_IG_DIR,
    use_docker: bool = True,
    clean: bool = False,
    docker_image: str = DEFAULT_SUSHI_IMAGE,
    fhir_cache_dir: Path | None = None,
    timeout: int = 300,
) -> BuildResult:
    """Compile les sources FSH du Guide d'Implémentation FHIR Togo via SUSHI.

    Args:
        ig_dir: Répertoire racine de l'IG (contenant `sushi-config.yaml`).
        use_docker: Exécuter SUSHI dans un conteneur Docker éphémère (ADR D-07).
        clean: Supprimer `fsh-generated/` avant la compilation si True.
        docker_image: Image Docker SUSHI à utiliser (`fhir-sushi:latest` par défaut).
        fhir_cache_dir: Chemin du cache local de paquets FHIR (défaut `~/.fhir`).
        timeout: Délai maximal d'exécution en secondes.

    Returns:
        Instance de `BuildResult` décrivant le statut, les compteurs et les fichiers générés.

    Raises:
        FileNotFoundError: Si le répertoire `ig_dir` n'existe pas.
    """
    ig_path = Path(ig_dir)
    if not ig_path.exists():
        raise FileNotFoundError(f"Répertoire IG introuvable : {ig_path}")

    if clean:
        fsh_generated = ig_path / "fsh-generated"
        if fsh_generated.exists():
            logger.info("Nettoyage préalable de %s", fsh_generated)
            shutil.rmtree(fsh_generated)

    cache_dir = Path(fhir_cache_dir) if fhir_cache_dir is not None else (Path.home() / ".fhir")
    cmd = _build_sushi_command(
        ig_dir=ig_path,
        use_docker=use_docker,
        docker_image=docker_image,
        fhir_cache_dir=cache_dir,
    )
    logger.info("Exécution SUSHI : %s", " ".join(cmd))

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
        msg = f"Exécutable introuvable pour la compilation SUSHI : {exc}"
        logger.error(msg)
        return BuildResult(
            success=False,
            errors_count=1,
            warnings_count=0,
            generated_files=_collect_generated_resources(ig_path),
            log=msg,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"Expiration du délai de compilation SUSHI ({timeout}s) : {exc}"
        logger.error(msg)
        return BuildResult(
            success=False,
            errors_count=1,
            warnings_count=0,
            generated_files=_collect_generated_resources(ig_path),
            log=msg,
        )

    combined_log = "\n".join(
        part for part in (completed.stdout or "", completed.stderr or "") if part.strip()
    )
    errors_count, warnings_count = _parse_sushi_counts(combined_log, completed.returncode)
    generated_files = _collect_generated_resources(ig_path)
    success = completed.returncode == 0 and errors_count == 0

    logger.info(
        "Compilation SUSHI terminée (success=%s, errors=%d, warnings=%d, fichiers=%d)",
        success,
        errors_count,
        warnings_count,
        len(generated_files),
    )

    return BuildResult(
        success=success,
        errors_count=errors_count,
        warnings_count=warnings_count,
        generated_files=generated_files,
        log=combined_log,
    )
