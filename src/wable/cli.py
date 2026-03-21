import uuid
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

console = Console()

PROVIDERS = {
    "gcp": "wable.providers.gcp.GCPProvider",
}


def _load_provider(name: str):
    import importlib

    path = PROVIDERS.get(name)
    if not path:
        raise typer.BadParameter(f"Unknown provider '{name}'. Available: {', '.join(PROVIDERS)}")
    module_path, class_name = path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)()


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
    project: str = typer.Option(..., "--project", "-p", help="GCP project ID"),
    region: str = typer.Option("us-central1", "--region", "-r", help="GCP region"),
    bucket: str = typer.Option("", "--bucket", "-b", help="GCS bucket name (default: wable-<random>)"),
    provider: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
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
        raise typer.Exit(f"Terraform provisioning failed: {exc}")

    save_state(state)
    lithops_cfg = p.lithops_config(state)
    write_lithops_config(lithops_cfg)

    console.print("\n[green]Done.[/green] Resources provisioned.")
    console.print(f"  bucket  : [cyan]{state['bucket_name']}[/cyan]")
    console.print(f"  registry: [cyan]{state['repository_url']}[/cyan]")
    console.print(f"  lithops : [cyan]{Path.home() / '.lithops' / 'config'}[/cyan]")
    console.print("\nNext: run [bold]wable build[/bold] to build and push the container runtime.")


@app.command()
def run(
    cmd: str = typer.Option(..., "--cmd", "-c", help="Command template. Use {INPUT} as placeholder for chunk path."),
    input_file: Path = typer.Option(None, "--input", "-i", exists=True, help="Input file to split across workers"),
    lines_per_chunk: int = typer.Option(None, "--split", "-s", help="Lines per chunk (overrides --workers-based split)"),
    workers: int = typer.Option(10, "--workers", "-w", help="Number of parallel workers (ignored if --split is set)"),
    output_file: Path = typer.Option(None, "--output", "-o", help="Write aggregated output to file")
):
    """Execute a command across parallel cloud workers."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    # Load Lithops config
    from wable.config import load_lithops_config
    lithops_cfg = load_lithops_config()

    gcs_paths: list[str] | None = None

    if input_file:
        console.print(f"[bold]Splitting[/bold] [cyan]{input_file}[/cyan] → [cyan]{workers}[/cyan] workers")
        try:
            gcs_paths = split_and_upload(
                input_file=input_file,
                lines_per_chunk=lines_per_chunk,
                workers=workers,
                bucket_name=state["bucket_name"],
            )
        except Exception as exc:
            raise typer.Exit(f"Failed to upload chunks: {exc}")
        console.print(f"  chunks  : [cyan]{len(gcs_paths)}[/cyan]")
    else:
        console.print("[bold]Running[/bold] single command on 1 worker")

    console.print(f"  cmd     : [dim]{cmd}[/dim]\n")

    try:
        run_command(cmd=cmd, gcs_paths=gcs_paths, output_file=output_file, config=lithops_cfg)
    finally:
        if gcs_paths:
            delete_chunks(gcs_paths)

    if output_file:
        console.print(f"\n[green]Output saved →[/green] [cyan]{output_file}[/cyan]")


@app.command()
def build(
    provider: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
    """Build and push the container runtime image to the registry."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    p = _load_provider(provider)

    console.print(f"[bold]Building runtime image[/bold] (provider=[cyan]{provider}[/cyan])")

    try:
        image_url = p.build_image(state)
    except NotImplementedError as exc:
        raise typer.Exit(str(exc))
    except Exception as exc:
        raise typer.Exit(f"Docker build failed: {exc}")

    console.print(f"  image   : [cyan]{image_url}[/cyan]")
    console.print("[bold]Pushing image...[/bold]")

    try:
        p.push_image(state)
    except Exception as exc:
        raise typer.Exit(f"Docker push failed: {exc}")

    state["runtime_image"] = image_url
    save_state(state)

    lithops_cfg = p.lithops_config(state)
    write_lithops_config(lithops_cfg)

    console.print("[green]Done.[/green] Runtime image pushed and Lithops config updated.")
    console.print(f"  image   : [cyan]{image_url}[/cyan]")


@app.command()
def status(
    provider: str = typer.Option("gcp", "--provider", help="Cloud provider")
):
    """Check the status of the deployed runtime."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    p = _load_provider(provider)
    lithops_cfg = p.lithops_config(state)
    
    # Check runtime status
    from wable.core.runtime import check_runtime_exists
    
    console.print(f"[bold]Runtime status[/bold] (provider=[cyan]{provider}[/cyan])")
    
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
    provider: str = typer.Option("gcp", "--provider", help="Cloud provider")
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

    console.print(f"[bold]Deploying runtime[/bold] (provider=[cyan]{provider}[/cyan])")
    
    p = _load_provider(provider)
    lithops_cfg = p.lithops_config(state)
    
    # Deploy the runtime using Lithops
    from wable.core.runtime import deploy_runtime
    
    # Update Lithops config
    write_lithops_config(lithops_cfg)
    
    # Deploy the runtime
    try:
        from wable.core.runtime import deploy_runtime, DeployStatus
        status, service_name = deploy_runtime(lithops_cfg)
        
        if status == DeployStatus.DEPLOYED:
            console.print("[green]Done.[/green] Runtime deployed successfully.")
            if service_name:
                console.print(f"  service : [cyan]{service_name}[/cyan]")
        elif status == DeployStatus.FAILED:
            raise typer.Exit("Runtime deployment failed.")
        # ALREADY_EXISTS case already shows message from patched function
        
        # Save the service name to state for future runs
        if service_name:
            state["service_name"] = service_name
            save_state(state)
            
    except Exception as exc:
        raise typer.Exit(f"Runtime deployment failed: {exc}")


@app.command()
def clean(
    provider: str = typer.Option("gcp", "--provider", help="Cloud provider"),
    deployments: bool = typer.Option(False, "--deployments", help="Only clean up Lithops worker services, not all infrastructure."),
    chunks: bool = typer.Option(False, "--chunks", help="Clean up GCS chunks from the bucket.")
):
    """Destroy provisioned cloud resources. Use --deployments to only remove Lithops worker services. Use --chunks to clean GCS chunks."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise typer.Exit(str(exc))

    if deployments:
        console.print(f"[bold]Cleaning worker jobs[/bold] (provider=[cyan]{provider}[/cyan])")
        p = _load_provider(provider)
        lithops_cfg = p.lithops_config(state)
        
        try:
            from wable.core.cloudrun_utils import cleanup_jobs_gcp
            project_id = lithops_cfg['gcp']['project_name']
            region = lithops_cfg['gcp']['region']
            
            deleted_count = cleanup_jobs_gcp(project_id, region, prefix="lithops-worker-")
            
            console.print(f"[green]Done.[/green] Removed {deleted_count} worker jobs.")
            
            # Clear cached metadata
            import os
            cache_dir = os.path.expanduser("~/.lithops/cache/lithops.runtimes")
            if os.path.exists(cache_dir):
                import shutil
                shutil.rmtree(cache_dir)
                console.print("[green]Cleared[/green] Lithops runtime metadata cache.")
        except Exception as exc:
            raise typer.Exit(f"Worker cleanup failed: {exc}")

        # Also clean chunks if requested
        if chunks:
            console.print(f"[bold]Cleaning GCS chunks[/bold] (provider=[cyan]{provider}[/cyan])")
            try:
                from google.cloud import storage
                client = storage.Client()
                bucket_name = state["bucket_name"]
                bucket = client.bucket(bucket_name)
                
                # Get all chunks in wable-chunks/ prefix
                blobs = list(bucket.list_blobs(prefix="wable-chunks/"))
                
                if blobs:
                    # Batch delete all chunks at once
                    bucket.delete_blobs(blobs)
                    console.print(f"[green]Done.[/green] Removed {len(blobs)} GCS chunks.")
                else:
                    console.print("[green]Done.[/green] No GCS chunks found.")
            except Exception as exc:
                raise typer.Exit(f"Chunk cleanup failed: {exc}")
        return

    if chunks:
        console.print(f"[bold]Cleaning GCS chunks[/bold] (provider=[cyan]{provider}[/cyan])")
        try:
            from google.cloud import storage
            client = storage.Client()
            bucket_name = state["bucket_name"]
            bucket = client.bucket(bucket_name)
            
            # Get all chunks in wable-chunks/ prefix
            blobs = list(bucket.list_blobs(prefix="wable-chunks/"))
            
            if blobs:
                # Batch delete all chunks at once
                bucket.delete_blobs(blobs)
                console.print(f"[green]Done.[/green] Removed {len(blobs)} GCS chunks.")
            else:
                console.print("[green]Done.[/green] No GCS chunks found.")
        except Exception as exc:
            raise typer.Exit(f"Chunk cleanup failed: {exc}")
        return

    typer.confirm("This will destroy all provisioned resources. Continue?", abort=True)
    console.print(f"[bold]Destroying resources[/bold] (provider=[cyan]{provider}[/cyan])")

    p = _load_provider(provider)

    try:
        p.clean(state)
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
    reset: bool = typer.Option(False, "--reset", help="Reset to default configuration")
):
    """Configure Lithops runtime settings."""
    import yaml
    from pathlib import Path
    
    config_file = Path(__file__).parent.parent.parent / "config" / "lithops.yaml"
    
    if reset:
        # Reset to default values
        default_config = {
            'lithops': {
                'backend': 'gcp_cloudrun',
                'storage': 'gcp_storage',
                'log_level': 'WARNING'
            },
            'gcp_cloudrun': {
                'runtime_memory': 256,
                'runtime_timeout': 540,
                'max_workers': 800
            },
            'gcp_storage': {
                'storage_bucket': '${BUCKET_NAME}'
            },
            'gcp': {
                'project_name': '${PROJECT_ID}',
                'region': '${REGION}',
                'credentials_path': '${CREDENTIALS_PATH}'
            }
        }
        
        with open(config_file, 'w') as f:
            yaml.dump(default_config, f, default_flow_style=False)
        
        console.print("[green]Configuration reset to defaults[/green]")
        return
    
    # Load existing config
    if config_file.exists():
        with open(config_file, 'r') as f:
            cfg = yaml.safe_load(f)
    else:
        console.print("[yellow]No existing config found. Creating default config.[/yellow]")
        cfg = {
            'lithops': {},
            'gcp_cloudrun': {},
            'gcp_storage': {},
            'gcp': {}
        }
    
    # Apply overrides
    changes = []
    
    if memory is not None:
        cfg['gcp_cloudrun']['runtime_memory'] = memory
        changes.append(f"memory: {memory}MB")
    
    if timeout is not None:
        cfg['gcp_cloudrun']['runtime_timeout'] = timeout
        changes.append(f"timeout: {timeout}s")
    
    if workers is not None:
        cfg['gcp_cloudrun']['max_workers'] = workers
        changes.append(f"workers: {workers}")
    
    if log_level is not None:
        cfg['lithops']['log_level'] = log_level
        changes.append(f"log_level: {log_level}")
    
    if not changes:
        console.print("[yellow]No changes specified. Use --help to see options.[/yellow]")
        return
    
    # Save updated config
    config_file.parent.mkdir(parents=True, exist_ok=True)
    with open(config_file, 'w') as f:
        yaml.dump(cfg, f, default_flow_style=False)
    
    console.print(f"[green]Configuration updated:[/green]")
    for change in changes:
        console.print(f"  • {change}")
    
    console.print(f"\n[cyan]Config saved to:[/cyan] {config_file}")
    console.print("[dim]Run 'wable build' to apply changes to existing deployments.[/dim]")
