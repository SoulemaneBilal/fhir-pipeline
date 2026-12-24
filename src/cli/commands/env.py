"""Commandes CLI du domaine ENV Diagnostic de l'environnement d'exécution.

Fournit la commande ``env check``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table

env_app = typer.Typer(
    name="env",
    help="Diagnostic de l'environnement d'exécution et des outils requis (Python, uv, Docker).",
    no_args_is_help=True,
)

console = Console()


def collect_environment_diagnostics() -> dict[str, Any]:
    """Collecte l'état complet de l'environnement hôte et des outils."""
    diag: dict[str, Any] = {}

    # 1. Python runtime
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 11)
    py_exact_branch = sys.version_info.major == 3 and sys.version_info.minor == 11
    diag["python"] = {
        "version": py_ver,
        "executable": sys.executable,
        "is_supported": py_ok,
        "is_recommended_3_11": py_exact_branch,
        "status": "OK" if py_exact_branch else ("WARNING" if py_ok else "ERROR"),
        "detail": "Python >= 3.11 conforme" if py_ok else "Python 3.11+ obligatoire",
    }

    # 2. uv package manager
    uv_path = shutil.which("uv")
    uv_ver = None
    if uv_path:
        try:
            res = subprocess.run(
                [uv_path, "--version"], capture_output=True, text=True, check=False
            )
            if res.returncode == 0:
                uv_ver = res.stdout.strip()
        except OSError:
            pass
    diag["uv"] = {
        "installed": uv_path is not None,
        "path": uv_path or "Non trouvé dans le PATH",
        "version": uv_ver or "Inconnue",
        "status": "OK" if uv_path else "ERROR",
    }

    # 3. Docker CLI
    docker_path = shutil.which("docker")
    docker_ver = None
    if docker_path:
        try:
            res = subprocess.run(
                [docker_path, "--version"], capture_output=True, text=True, check=False
            )
            if res.returncode == 0:
                docker_ver = res.stdout.strip()
        except OSError:
            pass
    diag["docker_cli"] = {
        "installed": docker_path is not None,
        "path": docker_path or "Non trouvé dans le PATH",
        "version": docker_ver or "Inconnue",
        "status": "OK" if docker_path else "ERROR",
    }

    # 4. Docker Daemon reachability
    daemon_running = False
    daemon_detail = "Injoignable"
    if docker_path:
        try:
            res = subprocess.run(
                [docker_path, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                daemon_running = True
                daemon_detail = f"Opérationnel (v{res.stdout.strip()})"
            else:
                err_snippet = (res.stderr.strip() or "Démon non démarré")[:80]
                daemon_detail = f"Inactif / Erreur ({err_snippet})"
        except OSError as e:
            daemon_detail = f"Erreur système : {e}"

    diag["docker_daemon"] = {
        "reachable": daemon_running,
        "detail": daemon_detail,
        "status": "OK" if daemon_running else "WARNING",
    }

    # 5. Container services
    services_status: dict[str, Any] = {}
    expected_services = ["postgres", "hapi-fhir", "openhim-core", "openhim-console", "mongodb"]
    if daemon_running and docker_path:
        try:
            ps_res = subprocess.run(
                [docker_path, "ps", "-a", "--format", "{{.Names}}|{{.Status}}|{{.Ports}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            containers = {}
            if ps_res.returncode == 0:
                for line in ps_res.stdout.strip().splitlines():
                    if "|" in line:
                        parts = line.split("|", 2)
                        c_name = parts[0].strip()
                        c_status = parts[1].strip()
                        c_ports = parts[2].strip() if len(parts) > 2 else ""
                        containers[c_name] = {"status": c_status, "ports": c_ports}

            for svc in expected_services:
                found = False
                for c_name, c_info in containers.items():
                    if svc in c_name:
                        services_status[svc] = {
                            "container": c_name,
                            "status": c_info["status"],
                            "ports": c_info["ports"],
                            "state": "UP" if "Up" in c_info["status"] else "DOWN",
                        }
                        found = True
                        break
                if not found:
                    services_status[svc] = {
                        "container": "-",
                        "status": "Non déployé",
                        "ports": "-",
                        "state": "NOT_FOUND",
                    }
        except OSError:
            pass

    diag["services"] = services_status
    return diag


@env_app.command(
    name="check",
    help="Vérifier l'environnement d'exécution (Python >= 3.11, uv, Docker daemon, conteneurs).",
)
def env_check(
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help="Afficher les détails exhaustifs de la configuration système.",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Sortie structurée au format JSON pour l'intégration CI/CD.",
        ),
    ] = False,
) -> None:
    """Exécute le diagnostic d'environnement complet."""
    diag = collect_environment_diagnostics()

    if json_output:
        import json

        console.print_json(json.dumps(diag, indent=2))
        return

    table = Table(title="Diagnostic de l'Environnement fhir-pipeline", border_style="cyan")
    table.add_column("Composant", style="bold cyan", min_width=16)
    table.add_column("Version / Localisation", style="white", min_width=32)
    table.add_column("Statut", justify="center", min_width=10)

    # Python
    py = diag["python"]
    py_badge = (
        "[green]OK[/green]"
        if py["status"] == "OK"
        else ("[yellow]AVERTISSEMENT[/yellow]" if py["status"] == "WARNING" else "[red]KO[/red]")
    )
    py_desc = f"{py['version']} ({py['executable']})" if verbose else f"v{py['version']}"
    table.add_row("Python", py_desc, py_badge)

    # uv
    uv = diag["uv"]
    uv_badge = "[green]OK[/green]" if uv["status"] == "OK" else "[red]KO[/red]"
    uv_desc = f"{uv['version']} ({uv['path']})" if verbose else uv["version"]
    table.add_row("uv Package Manager", uv_desc, uv_badge)

    # Docker CLI
    dcli = diag["docker_cli"]
    dcli_badge = "[green]OK[/green]" if dcli["status"] == "OK" else "[red]KO[/red]"
    dcli_desc = f"{dcli['version']} ({dcli['path']})" if verbose else dcli["version"]
    table.add_row("Docker CLI", dcli_desc, dcli_badge)

    # Docker Daemon
    ddaemon = diag["docker_daemon"]
    ddaemon_badge = "[green]OK[/green]" if ddaemon["status"] == "OK" else "[yellow]INACTIF[/yellow]"
    table.add_row("Docker Daemon", ddaemon["detail"], ddaemon_badge)

    console.print(table)

    # Service table if services present
    if diag["services"]:
        svc_table = Table(title="État des Services Conteneurisés Détectés", border_style="blue")
        svc_table.add_column("Service Attendu", style="bold white")
        svc_table.add_column("Conteneur Détecté", style="cyan")
        svc_table.add_column("Statut d'Exécution", style="white")
        svc_table.add_column("Ports", style="dim")
        svc_table.add_column("État", justify="center")

        for svc_name, svc_info in diag["services"].items():
            state_color = (
                "[green]UP[/green]"
                if svc_info["state"] == "UP"
                else (
                    "[yellow]ARRÊTÉ[/yellow]"
                    if svc_info["state"] == "DOWN"
                    else "[dim]NON INSTANCIÉ[/dim]"
                )
            )
            svc_table.add_row(
                svc_name,
                svc_info["container"],
                svc_info["status"],
                svc_info["ports"] or "-",
                state_color,
            )
        console.print(svc_table)
