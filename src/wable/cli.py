import uuid
import warnings
from pathlib import Path

import typer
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

warnings.filterwarnings("ignore", category=SyntaxWarning, module="lithops")

console = Console()

PROVIDERS = {
    "gcp": "wable.providers.gcp.GCPProvider",
    "aws": "wable.providers.aws.AWSProvider",
}

GCS_CHUNK_PREFIX = "wable-chunks/"


def _load_provider(name: str) -> object:
    import importlib

    path = PROVIDERS.get(name)
    if not path:
        raise typer.BadParameter(f"Unknown provider '{name}'. Available: {', '.join(PROVIDERS)}")
    module_path, class_name = path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)()


def _cleanup_gcs_chunks(bucket_name: str) -> int:
    from google.cloud import storage
    client = storage.Client()
    bucket = client.bucket(bucket_name)
    blobs = list(bucket.list_blobs(prefix=GCS_CHUNK_PREFIX))
    if blobs:
        bucket.delete_blobs(blobs)
    return len(blobs)


def _deploy_runtime(lithops_cfg: dict, state: dict) -> None:
    """Deploy the Lithops runtime and update state with service name."""
    from wable.core.runtime import deploy_runtime, DeployStatus
    status, service_name = deploy_runtime(lithops_cfg)
    
    if status == DeployStatus.DEPLOYED:
        console.print("[green]Done.[/green] Runtime deployed successfully.")
        if service_name:
            console.print(f"  service : [cyan]{service_name}[/cyan]")
    elif status == DeployStatus.FAILED:
        raise typer.Exit("Runtime deployment failed.")
    
    if service_name:
        state["service_name"] = service_name
        save_state(state)


def _cleanup_worker_jobs(lithops_cfg: dict) -> int:
    """Clean up Lithops worker jobs and clear runtime metadata cache."""
    from wable.core.cloudrun_utils import cleanup_jobs_gcp
    project_id = lithops_cfg['gcp']['project_name']
    region = lithops_cfg['gcp']['region']
    
    deleted_count = cleanup_jobs_gcp(project_id, region, prefix="lithops-worker-")
    
    console.print(f"[green]Done.[/green] Removed {deleted_count} worker jobs.")
    
    # Clear cached metadata
    import os
    import shutil
    cache_dir = os.path.expanduser("~/.lithops/cache/lithops.runtimes")
    if os.path.exists(cache_dir):
        shutil.rmtree(cache_dir)
        console.print("[green]Cleared[/green] Lithops runtime metadata cache.")
    
    return deleted_count


def _load_config_from_file(file_path: Path) -> None:
    """Load Lithops configuration from a YAML file and save it."""
    from wable.config import LITHOPS_CONFIG_FILE
    import yaml
    
    console.print(f"[bold]Loading configuration from:[/bold] {file_path}")
    try:
        with open(file_path, 'r') as f:
            new_cfg = yaml.safe_load(f)
        if not new_cfg:
            console.print("[red]Invalid or empty configuration file.[/red]")
            raise typer.Exit(1)
        
        LITHOPS_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        LITHOPS_CONFIG_FILE.write_text(yaml.dump(new_cfg, default_flow_style=False))
        console.print(f"[green]Configuration loaded and saved to:[/green] {LITHOPS_CONFIG_FILE}")
    except Exception as exc:
        console.print(f"[red]Failed to load configuration:[/red] {exc}")
        raise typer.Exit(1)


app = typer.Typer(help="Wable - Parallel cloud command runner")

@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(False, "--version", help="Show version and exit"),
    ctx: typer.Context = typer.Context
):
    """Wable - Parallel cloud command runner"""
    if version:
        typer.echo(f"wable {__version__}")
        raise typer.Exit()
    elif ctx.invoked_subcommand is None:
        # Show help if no command provided
        typer.echo(ctx.get_help())


@app.command()
def init(
    project: str = typer.Option(..., "--project", "-p", help="GCP project ID or AWS account ID"),
    region: str = typer.Option(None, "--region", "-r", help="Cloud region (uses provider default if not specified)"),
    bucket: str = typer.Option("", "--bucket", "-b", help="Bucket name (auto-generated if not specified)"),
    provider_name: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
    """Provision cloud resources and configure Lithops."""
    if not bucket:
        bucket = f"wable-{uuid.uuid4().hex[:8]}"

    console.print(f"[bold]Initializing wable[/bold] (provider=[cyan]{provider_name}[/cyan])")
    console.print(f"  project : [cyan]{project}[/cyan]")
    console.print(f"  region  : [cyan]{region}[/cyan]")
    console.print(f"  bucket  : [cyan]{bucket}[/cyan]")

    provider = _load_provider(provider_name)

    try:
        state = provider.init(project_id=project, region=region, bucket_name=bucket)
    except Exception as exc:
        raise typer.Exit(f"Terraform provisioning failed: {exc}")

    save_state(state)
    lithops_cfg = provider.lithops_config(state)
    write_lithops_config(lithops_cfg)

    console.print("\n[green]Done.[/green] Resources provisioned.")
    console.print(f"  bucket  : [cyan]{state['bucket_name']}[/cyan]")
    if state.get('repository_url'):
        console.print(f"  registry: [cyan]{state['repository_url']}[/cyan]")
    console.print(f"  lithops : [cyan]{Path.home() / '.lithops' / 'config'}[/cyan]")
    console.print("\nNext: run [bold]wable build[/bold] to build and push the container runtime.")


@app.command()
def run(
    cmd: str = typer.Option(..., "--cmd", "-c", help="Command template. Use {INPUT} as placeholder for chunk path."),
    input_file: Path = typer.Option(None, "--input", "-i", exists=True, help="Input file to split across workers"),
    lines_per_chunk: int = typer.Option(100, "--split", "-s", help="Number of lines per chunk"),
    no_split: Path = typer.Option(None, "--no-split", exists=True, help="File to broadcast to all workers without splitting"),
    workers: int = typer.Option(None, "--workers", "-w", help="Number of workers (required with --no-split)"),
    output_file: Path = typer.Option(None, "--output", "-o", help="Write aggregated output to file")
):
    """Execute a command across parallel cloud workers."""
    if no_split and input_file:
        console.print("[red]Cannot use --input and --no-split together.[/red]")
        raise typer.Exit(1)

    if no_split and not workers:
        console.print("[red]--workers is required with --no-split.[/red]")
        raise typer.Exit(1)

    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    provider = _load_provider(state["provider"])
    provider.apply_patches()

    from wable.config import load_lithops_config
    lithops_cfg = load_lithops_config()

    chunk_keys: list[str] | None = None

    if no_split:
        from wable.core.splitter import upload_file
        console.print(f"[bold]Uploading[/bold] [cyan]{no_split}[/cyan] (no-split, {workers} workers)")
        try:
            run_id, key = upload_file(
                input_file=no_split,
                bucket_name=state["bucket_name"],
                config=lithops_cfg,
            )
        except Exception as exc:
            raise typer.Exit(f"Failed to upload file: {exc}")
        chunk_keys = [key] * workers
    elif input_file:
        console.print(f"[bold]Splitting[/bold] [cyan]{input_file}[/cyan] ({lines_per_chunk} lines/chunk)")
        try:
            run_id, chunk_keys = split_and_upload(
                input_file=input_file,
                lines_per_chunk=lines_per_chunk,
                bucket_name=state["bucket_name"],
                config=lithops_cfg,
            )
        except Exception as exc:
            raise typer.Exit(f"Failed to upload chunks: {exc}")
        console.print(f"  chunks  : [cyan]{len(chunk_keys)}[/cyan]")
    else:
        console.print("[bold]Running[/bold] single command on 1 worker")

    console.print(f"  cmd     : [dim]{cmd}[/dim]\n")

    try:
        run_command(
            cmd=cmd,
            bucket_name=state["bucket_name"],
            chunk_keys=chunk_keys,
            output_file=output_file,
            config=lithops_cfg,
        )
    finally:
        if chunk_keys:
            keys_to_delete = list(set(chunk_keys))
            delete_chunks(state["bucket_name"], keys_to_delete, config=lithops_cfg)

    if output_file:
        console.print(f"\n[green]Output saved →[/green] [cyan]{output_file}[/cyan]")


@app.command()
def build(
    provider_name: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
    """Build and push the container runtime image to the registry."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    provider = _load_provider(provider_name)

    from wable.config import get_dockerfile_dir, CUSTOM_DOCKERFILE
    docker_dir = get_dockerfile_dir(provider_name)

    console.print(f"[bold]Building runtime image[/bold] (provider=[cyan]{provider_name}[/cyan])")
    if CUSTOM_DOCKERFILE.exists():
        console.print(f"  dockerfile : [cyan]{CUSTOM_DOCKERFILE}[/cyan]")

    try:
        image_url = provider.build_image(state, docker_dir=docker_dir)
    except NotImplementedError as exc:
        raise typer.Exit(str(exc))
    except Exception as exc:
        raise typer.Exit(f"Docker build failed: {exc}")

    console.print(f"  image   : [cyan]{image_url}[/cyan]")
    console.print("[bold]Pushing image...[/bold]")

    try:
        provider.push_image(state)
    except Exception as exc:
        raise typer.Exit(f"Docker push failed: {exc}")

    state["runtime_image"] = image_url
    save_state(state)

    lithops_cfg = provider.lithops_config(state)
    write_lithops_config(lithops_cfg)

    console.print("[green]Done.[/green] Runtime image pushed and Lithops config updated.")
    console.print(f"  image   : [cyan]{image_url}[/cyan]")


@app.command()
def status(
    provider_name: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
    """Check the status of the deployed runtime."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    provider = _load_provider(provider_name)
    lithops_cfg = provider.lithops_config(state)
    
    from wable.core.runtime import check_runtime_exists
    
    console.print(f"[bold]Runtime status[/bold] (provider=[cyan]{provider_name}[/cyan])")
    
    if state.get("runtime_image"):
        console.print(f"  image   : [green]{state['runtime_image']}[/green]")
    else:
        console.print("  image   : [red]Not built[/red]")
        console.print("\n[yellow]Run 'wable build' to build the runtime image.[/yellow]")
        return
    
    if check_runtime_exists(lithops_cfg):
        console.print("  runtime : [green]Deployed and active[/green]")
    else:
        console.print("  runtime : [red]Not deployed[/red]")
        console.print("\n[yellow]Run 'wable deploy' to deploy the runtime.[/yellow]")


@app.command()
def deploy(
    provider_name: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
    """Deploy the Lithops runtime to the cloud."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    if not state.get("runtime_image"):
        raise typer.Exit(
            "No runtime image found. Run 'wable build' first to build and push the runtime image."
        )

    console.print(f"[bold]Deploying runtime[/bold] (provider=[cyan]{provider_name}[/cyan])")
    
    provider = _load_provider(provider_name)
    provider.apply_patches()
    lithops_cfg = provider.lithops_config(state)
    
    write_lithops_config(lithops_cfg)
    
    try:
        _deploy_runtime(lithops_cfg, state)
    except Exception as exc:
        raise typer.Exit(f"Runtime deployment failed: {exc}")


@app.command()
def clean(
    provider_name: str = typer.Option(None, "--provider", help="Cloud provider (auto-detected from state)"),
    deployments: bool = typer.Option(False, "--deployments", help="Only clean up Lithops worker services, not all infrastructure."),
    chunks: bool = typer.Option(False, "--chunks", help="Clean up GCS chunks from the bucket.")
):
    """Destroy provisioned cloud resources. Use --deployments to only remove Lithops worker services. Use --chunks to clean GCS chunks."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    if not provider_name:
        provider_name = state.get("provider", "gcp")

    if deployments:
        console.print(f"[bold]Cleaning worker jobs[/bold] (provider=[cyan]{provider_name}[/cyan])")
        provider = _load_provider(provider_name)
        lithops_cfg = provider.lithops_config(state)
        
        try:
            _cleanup_worker_jobs(lithops_cfg)
        except Exception as exc:
            raise typer.Exit(f"Worker cleanup failed: {exc}")
        return

    if chunks:
        console.print(f"[bold]Cleaning GCS chunks[/bold] (provider=[cyan]{provider_name}[/cyan])")
        try:
            count = _cleanup_gcs_chunks(state["bucket_name"])
            if count > 0:
                console.print(f"[green]Done.[/green] Removed {count} GCS chunks.")
            else:
                console.print("[green]Done.[/green] No GCS chunks found.")
        except Exception as exc:
            raise typer.Exit(f"Chunk cleanup failed: {exc}")
        return

    typer.confirm("This will destroy all provisioned resources. Continue?", abort=True)
    console.print(f"[bold]Destroying resources[/bold] (provider=[cyan]{provider_name}[/cyan])")

    provider = _load_provider(provider_name)

    try:
        provider.clean(state)
    except Exception as exc:
        raise typer.Exit(f"Terraform destroy failed: {exc}")

    delete_state()
    console.print("[green]Done.[/green] All resources destroyed.")


@app.command()
def config(
    memory: int = typer.Option(None, "--memory", help="Runtime memory per worker (MB)"),
    timeout: int = typer.Option(None, "--timeout", help="Runtime timeout per execution (seconds)"),
    workers: int = typer.Option(None, "--workers", help="Maximum concurrent workers"),
    log_level: str = typer.Option(None, "--log-level", help="Log level"),
    file: Path = typer.Option(None, "--file", "-f", exists=True, help="Load configuration from a Lithops YAML file"),
    dockerfile: Path = typer.Option(None, "--dockerfile", exists=True, help="Set a custom Dockerfile for runtime builds"),
    reset_dockerfile: bool = typer.Option(False, "--reset-dockerfile", help="Revert to the default bundled Dockerfile"),
    show: bool = typer.Option(False, "--show", help="Show current configuration")
):
    """Configure Lithops runtime settings."""
    from wable.config import read_lithops_config, LITHOPS_CONFIG_FILE
    import yaml
    
    if file:
        _load_config_from_file(file)
        return
    
    cfg = read_lithops_config()
    
    if not cfg:
        console.print("[red]No Lithops config found.[/red] Run 'wable init' first.")
        raise typer.Exit(1)
    
    if show:
        from wable.config import CUSTOM_DOCKERFILE
        console.print("[bold]Current Lithops configuration:[/bold]\n")
        console.print(yaml.dump(cfg, default_flow_style=False))
        if CUSTOM_DOCKERFILE.exists():
            console.print(f"[bold]Custom Dockerfile:[/bold] {CUSTOM_DOCKERFILE}")
        else:
            console.print("[bold]Dockerfile:[/bold] default (bundled)")
        return
    
    if reset_dockerfile:
        from wable.config import reset_dockerfile as _reset_dockerfile
        _reset_dockerfile()
        console.print("[green]Dockerfile reset to default.[/green]")
        return
    
    if dockerfile:
        from wable.config import set_custom_dockerfile
        warnings = set_custom_dockerfile(dockerfile)
        console.print(f"[green]Custom Dockerfile set:[/green] {dockerfile}")
        for w in warnings:
            console.print(f"  [yellow]Warning:[/yellow] {w}")
        console.print("[dim]Run 'wable build' to rebuild with the new Dockerfile.[/dim]")
        return
    
    changes = []
    
    if memory is not None:
        cfg.setdefault('gcp_cloudrun', {})['runtime_memory'] = memory
        changes.append(f"memory: {memory}MB")
    
    if timeout is not None:
        cfg.setdefault('gcp_cloudrun', {})['runtime_timeout'] = timeout
        changes.append(f"timeout: {timeout}s")
    
    if workers is not None:
        cfg.setdefault('gcp_cloudrun', {})['max_workers'] = workers
        changes.append(f"workers: {workers}")
    
    if log_level is not None:
        cfg.setdefault('lithops', {})['log_level'] = log_level
        changes.append(f"log_level: {log_level}")
    
    if not changes:
        console.print("[yellow]No changes specified. Use --help to see options.[/yellow]")
        console.print("[dim]Tip: Use --show to view current configuration[/dim]")
        return
    
    # Save updated config
    LITHOPS_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    LITHOPS_CONFIG_FILE.write_text(yaml.dump(cfg, default_flow_style=False))
    
    console.print("[green]Configuration updated:[/green]")
    for change in changes:
        console.print(f"  • {change}")
    
    console.print(f"\n[cyan]Config saved to:[/cyan] {LITHOPS_CONFIG_FILE}")
    console.print("[dim]Note: Changes will apply to new deployments. Redeploy runtime if needed.[/dim]")
