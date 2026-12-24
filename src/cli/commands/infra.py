"""Commandes CLI du domaine INFRA Supervision de l'infrastructure Docker Compose.

Fournit la commande ``infra status``.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel

infra_app = typer.Typer(
    name="infra",
    help="Supervision et diagnostic de l'infrastructure Docker Compose du projet.",
    no_args_is_help=True,
)

console = Console()


@infra_app.command(
    name="status",
    help="Superviser l'état opérationnel des conteneurs de l'infrastructure Docker Compose.",
)
def infra_status(
    compose_file: Annotated[
        Path,
        typer.Option(
            "--compose-file",
            "-f",
            help="Chemin du fichier Docker Compose.",
        ),
    ] = Path("docker-compose.yml"),
) -> None:
    """Affiche le statut de l'infrastructure Docker."""
    if not compose_file.exists():
        console.print(
            Panel(
                f"[yellow]Le fichier de configuration Docker Compose ([bold]{compose_file}[/bold]) "
                "n'est pas encore présent dans le dépôt racine.\n"
                "Pour déployer les services de l'Étape 1 : configurez docker-compose.yml.[/yellow]",
                title="Infrastructure Docker",
                border_style="yellow",
            )
        )
        return

    # Check docker compose ps
    docker_path = shutil.which("docker")
    if not docker_path:
        console.print("[red]Binaire docker non trouvé.[/red]")
        return

    try:
        res = subprocess.run(
            [docker_path, "compose", "-f", str(compose_file), "ps"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            console.print(Panel(res.stdout, title="État Docker Compose", border_style="green"))
        else:
            console.print(f"[red]Erreur docker compose ps : {res.stderr}[/red]")
    except OSError as e:
        console.print(f"[red]Échec d'exécution de docker compose : {e}[/red]")
