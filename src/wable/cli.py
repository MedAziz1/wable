import uuid
from pathlib import Path

import click
from rich.console import Console

from wable import __version__
from wable.config import (
    delete_state,
    load_state,
    save_state,
    write_lithops_config,
)
from wable.core.runner import run_command
from wable.core.splitter import delete_chunks, split_and_upload

console = Console()

PROVIDERS = {
    "gcp": "wable.providers.gcp.GCPProvider",
}


def _load_provider(name: str):
    import importlib

    path = PROVIDERS.get(name)
    if not path:
        raise click.ClickException(f"Unknown provider '{name}'. Available: {', '.join(PROVIDERS)}")
    module_path, class_name = path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)()


@click.group()
@click.version_option(__version__, prog_name="wable")
def cli():
    pass


@cli.command()
@click.option("--project", "-p", required=True, help="GCP project ID")
@click.option("--region", "-r", default="us-central1", show_default=True, help="GCP region")
@click.option(
    "--bucket",
    "-b",
    default="",
    help="GCS bucket name (default: wable-<random>)",
)
@click.option(
    "--provider",
    default="gcp",
    show_default=True,
    type=click.Choice(list(PROVIDERS)),
    help="Cloud provider",
)
def init(project: str, region: str, bucket: str, provider: str):
    """Provision cloud resources and configure Lithops."""
    if not bucket:
        bucket = f"wable-{uuid.uuid4().hex[:8]}"

    console.print(f"[bold]Initializing wable[/bold] (provider=[cyan]{provider}[/cyan])")
    console.print(f"  project : [cyan]{project}[/cyan]")
    console.print(f"  region  : [cyan]{region}[/cyan]")
    console.print(f"  bucket  : [cyan]{bucket}[/cyan]")

    p = _load_provider(provider)

    try:
        state = p.init(project_id=project, region=region, bucket_name=bucket)
    except Exception as exc:
        raise click.ClickException(f"Terraform provisioning failed: {exc}") from exc

    save_state(state)
    lithops_cfg = p.lithops_config(state)
    write_lithops_config(lithops_cfg)

    console.print("\n[green]Done.[/green] Resources provisioned.")
    console.print(f"  bucket  : [cyan]{state['bucket_name']}[/cyan]")
    console.print(f"  registry: [cyan]{state['repository_url']}[/cyan]")
    console.print(f"  lithops : [cyan]{Path.home() / '.lithops' / 'config'}[/cyan]")
    console.print("\nNext: run [bold]wable build[/bold] to build and push the container runtime.")


@cli.command()
@click.option("--cmd", "-c", required=True, help="Command template. Use {INPUT} as placeholder for chunk path.")
@click.option("--input", "-i", "input_file", default=None, type=click.Path(exists=True, path_type=Path), help="Input file to split across workers")
@click.option("--split", "-s", "lines_per_chunk", default=None, type=int, help="Lines per chunk (overrides --workers-based split)")
@click.option("--workers", "-w", default=10, show_default=True, type=int, help="Number of parallel workers (ignored if --split is set)")
@click.option("--output", "-o", "output_file", default=None, type=click.Path(path_type=Path), help="Write aggregated output to file")
def run(cmd: str, input_file: Path | None, lines_per_chunk: int | None, workers: int, output_file: Path | None):
    """Execute a command across parallel cloud workers."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc

    gcs_paths: list[str] | None = None

    if input_file:
        console.print(f"[bold]Splitting[/bold] [cyan]{input_file}[/cyan] → [cyan]{workers}[/cyan] workers")
        try:
            gcs_paths = split_and_upload(
                input_file=input_file,
                bucket_name=state["bucket_name"],
                workers=workers,
                lines_per_chunk=lines_per_chunk,
            )
        except Exception as exc:
            raise click.ClickException(f"Failed to upload chunks: {exc}") from exc
        console.print(f"  chunks  : [cyan]{len(gcs_paths)}[/cyan]")
    else:
        console.print("[bold]Running[/bold] single command on 1 worker")

    console.print(f"  cmd     : [dim]{cmd}[/dim]\n")

    try:
        run_command(cmd=cmd, gcs_paths=gcs_paths, output_file=output_file)
    finally:
        if gcs_paths:
            delete_chunks(gcs_paths)

    if output_file:
        console.print(f"\n[green]Output saved →[/green] [cyan]{output_file}[/cyan]")


@cli.command()
@click.option(
    "--provider",
    default="gcp",
    show_default=True,
    type=click.Choice(list(PROVIDERS)),
    help="Cloud provider",
)
def build(provider: str):
    """Build and push the container runtime image to the registry."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc

    p = _load_provider(provider)

    console.print(f"[bold]Building runtime image[/bold] (provider=[cyan]{provider}[/cyan])")

    try:
        image_url = p.build_image(state)
    except NotImplementedError as exc:
        raise click.ClickException(str(exc)) from exc
    except Exception as exc:
        raise click.ClickException(f"Docker build failed: {exc}") from exc

    console.print(f"  image   : [cyan]{image_url}[/cyan]")
    console.print("[bold]Pushing image...[/bold]")

    try:
        p.push_image(state)
    except Exception as exc:
        raise click.ClickException(f"Docker push failed: {exc}") from exc

    state["runtime_image"] = image_url
    save_state(state)

    lithops_cfg = p.lithops_config(state)
    write_lithops_config(lithops_cfg)

    console.print("[green]Done.[/green] Runtime image pushed and Lithops config updated.")
    console.print(f"  image   : [cyan]{image_url}[/cyan]")


@cli.command()
@click.option(
    "--provider",
    default="gcp",
    show_default=True,
    type=click.Choice(list(PROVIDERS)),
    help="Cloud provider",
)
@click.confirmation_option(prompt="This will destroy all provisioned resources. Continue?")
def clean(provider: str):
    """Destroy all provisioned cloud resources."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc

    console.print(f"[bold]Destroying resources[/bold] (provider=[cyan]{provider}[/cyan])")

    p = _load_provider(provider)

    try:
        p.clean(state)
    except Exception as exc:
        raise click.ClickException(f"Terraform destroy failed: {exc}") from exc

    delete_state()
    console.print("[green]Done.[/green] All resources destroyed.")
