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
            raise click.ClickException(f"Failed to upload chunks: {exc}") from exc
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
def status(provider: str):
    """Check the status of the deployed runtime."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc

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


@cli.command()
@click.option(
    "--provider",
    default="gcp",
    show_default=True,
    type=click.Choice(list(PROVIDERS)),
    help="Cloud provider",
)
def deploy(provider: str):
    """Deploy the Lithops runtime to the cloud."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc

    if not state.get("runtime_image"):
        raise click.ClickException(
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
        status = deploy_runtime(lithops_cfg)
        
        if status == DeployStatus.ALREADY_EXISTS:
            console.print("[green]Done.[/green] Runtime already exists.")
        elif status == DeployStatus.DEPLOYED:
            console.print("[green]Done.[/green] Runtime deployed successfully.")
        else:
            raise click.ClickException("Runtime deployment failed.")
    except Exception as exc:
        raise click.ClickException(f"Runtime deployment failed: {exc}") from exc


@cli.command()
@click.option(
    "--provider",
    default="gcp",
    show_default=True,
    type=click.Choice(list(PROVIDERS)),
    help="Cloud provider",
)
@click.option("--deployments", is_flag=True, help="Only clean up Lithops worker services, not all infrastructure.")
@click.pass_context
def clean(ctx: click.Context, provider: str, deployments: bool):
    """Destroy provisioned cloud resources. Use --deployments to only remove Lithops worker services."""
    try:
        state = load_state()
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc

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
        except Exception as exc:
            raise click.ClickException(f"Worker cleanup failed: {exc}") from exc
        return

    click.confirm("This will destroy all provisioned resources. Continue?", abort=True)
    console.print(f"[bold]Destroying resources[/bold] (provider=[cyan]{provider}[/cyan])")

    p = _load_provider(provider)

    try:
        p.clean(state)
    except Exception as exc:
        raise click.ClickException(f"Terraform destroy failed: {exc}") from exc

    delete_state()
    console.print("[green]Done.[/green] All resources destroyed.")


@cli.command()
@click.option("--memory", type=int, help="Runtime memory per worker (MB)")
@click.option("--timeout", type=int, help="Runtime timeout per execution (seconds)")
@click.option("--workers", type=int, help="Maximum concurrent workers")
@click.option("--log-level", type=click.Choice(["INFO", "WARNING", "ERROR"]), help="Log level")
@click.option("--reset", is_flag=True, help="Reset to default configuration")
def config(memory: int, timeout: int, workers: int, log_level: str, reset: bool):
    """Configure Lithops settings for performance tuning."""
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
