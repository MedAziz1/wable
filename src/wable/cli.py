import logging
import uuid
import warnings
from enum import Enum
from pathlib import Path
from typing import Annotated

import typer
import yaml
from rich.console import Console

from wable import __version__
from wable.config import (
    delete_state,
    lithops_config_file,
    load_state,
    save_state,
    write_lithops_config,
)
from wable.core.runner import run_command
from wable.core.splitter import (
    delete_chunks,
    read_file_bytes,
    split_and_upload,
    split_file,
)
from wable.core.utils import DeployStatus

warnings.filterwarnings("ignore", category=SyntaxWarning, module="lithops")

console = Console()
VERBOSE = False


class ProviderType(str, Enum):
    """Supported cloud providers."""

    GCP = "gcp"
    AWS = "aws"


PROVIDERS = {
    "gcp": "wable.providers.gcp.GCPProvider",
    "aws": "wable.providers.aws.AWSProvider",
}

_BACKEND_CONFIG_KEYS = {
    "gcp": "gcp_cloudrun",
    "aws": "aws_lambda",
}


def _load_provider(name: str) -> object:
    import importlib

    path = PROVIDERS.get(name)
    if not path:
        raise typer.BadParameter(
            f"Unknown provider '{name}'. Available: {', '.join(PROVIDERS)}"
        )
    module_path, class_name = path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)()


def _resolve_provider(
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    gcp_flag: bool = False,
    aws_flag: bool = False,
    ctx: typer.Context | None = None,
) -> ProviderType:
    """Resolve provider from explicit flag, --provider option, or context."""
    if gcp_flag and aws_flag:
        raise typer.BadParameter("Cannot specify both --gcp and --aws")
    if gcp_flag:
        return ProviderType.GCP
    if aws_flag:
        return ProviderType.AWS
    if provider:
        return provider
    if ctx and ctx.meta.get("provider"):
        return ctx.meta["provider"]
    raise typer.BadParameter("Specify --gcp, --aws, or --provider")


def _load_state_required(provider_name: str) -> dict:
    """Load state for a provider or exit with helpful error message."""
    try:
        return load_state(provider_name)
    except FileNotFoundError:
        raise typer.Exit(
            f"State not found for provider '{provider_name}'. Run 'wable init --provider {provider_name}' first."
        )


def _get_provider_config(state: dict, provider_name: str = "gcp") -> tuple:
    """Load provider and Lithops config, returning both."""
    provider = _load_provider(provider_name)
    cfg = provider.lithops_config(state)
    if VERBOSE:
        cfg.setdefault("lithops", {})["log_level"] = "DEBUG"
    return provider, cfg


def _deploy_runtime(
    lithops_cfg: dict, state: dict, provider_name: str, force: bool = False
) -> None:
    """Deploy the Lithops runtime and update state with service name."""
    from wable.core.runtime import deploy_runtime

    with console.status(f"[bold cyan]Deploying runtime to {provider_name}..."):
        status, service_name = deploy_runtime(lithops_cfg, force=force)

    if status == DeployStatus.FAILED:
        raise typer.Exit("Runtime deployment failed.")
    elif status == DeployStatus.ALREADY_EXISTS:
        console.print(
            "[yellow]Runtime already exists.[/yellow] Use --force to redeploy:"
        )
        console.print(f"  wable deploy --provider {provider_name} --force")
        return

    console.print("[green]Done.[/green] Runtime deployed successfully.")
    if service_name:
        console.print(f"  service : [cyan]{service_name}[/cyan]")
        state["service_name"] = service_name
        save_state(state, provider_name)


app = typer.Typer(help="Wable - Parallel cloud command runner")


@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(False, "--version", help="Show version and exit"),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug logging (Lithops and wable)"
    ),
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    ctx: typer.Context = typer.Context,
):
    """Wable - Parallel cloud command runner"""
    global VERBOSE
    VERBOSE = verbose
    if verbose:
        logging.basicConfig(
            level=logging.DEBUG,
            format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        )
    if version:
        typer.echo(f"wable {__version__}")
        raise typer.Exit()

    if gcp and aws:
        raise typer.BadParameter("Cannot specify both --gcp and --aws")

    if gcp:
        ctx.meta["provider"] = ProviderType.GCP
    elif aws:
        ctx.meta["provider"] = ProviderType.AWS
    else:
        ctx.meta["provider"] = None

    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command()
def config(
    memory: int = typer.Option(None, "--memory", help="Runtime memory per worker (MB)"),
    cpu: float = typer.Option(
        None, "--cpu", help="Runtime CPU per worker (0.25-8, GCP Cloud Run)"
    ),
    timeout: int = typer.Option(
        None, "--timeout", help="Runtime timeout per execution (seconds)"
    ),
    workers: int = typer.Option(None, "--workers", help="Maximum concurrent workers"),
    log_level: str = typer.Option(
        None,
        "--log-level",
        help="Log level (DEBUG|INFO|WARNING|ERROR|CRITICAL)",
        case_sensitive=False,
        autocompletion=lambda: ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
    ),
    dockerfile: Path = typer.Option(
        None,
        "--dockerfile",
        exists=True,
        help="Set a custom Dockerfile for runtime builds",
    ),
    reset_dockerfile: bool = typer.Option(
        False, "--reset-dockerfile", help="Revert to the default bundled Dockerfile"
    ),
    tools_script: Path = typer.Option(
        None,
        "--tools-script",
        exists=True,
        help="Set a custom tools install script (.sh) for runtime builds",
    ),
    reset_tools_script: bool = typer.Option(
        False, "--reset-tools-script", help="Revert to the default bundled tools"
    ),
    show: bool = typer.Option(False, "--show", help="Show current configuration"),
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    ctx: typer.Context = typer.Context,
):
    """Configure Lithops runtime settings."""
    from wable.config import (
        custom_dockerfile_path,
        custom_tools_script_path,
        read_lithops_config,
    )

    provider = _resolve_provider(provider, gcp, aws, ctx)
    provider_name = provider.value
    backend_key = _BACKEND_CONFIG_KEYS[provider_name]

    cfg = read_lithops_config(provider_name)

    if not cfg:
        console.print("[red]No Lithops config found.[/red] Run 'wable init' first.")
        raise typer.Exit(1)

    if show:
        console.print("[bold]Current Lithops configuration:[/bold]\n")
        console.print(yaml.dump(cfg, default_flow_style=False))
        df_path = custom_dockerfile_path(provider_name)
        ts_path = custom_tools_script_path(provider_name)
        if df_path.exists():
            console.print(f"[bold]Custom Dockerfile:[/bold] {df_path}")
        else:
            console.print("[bold]Dockerfile:[/bold] default (bundled)")
        if ts_path.exists():
            console.print(f"[bold]Custom tools script:[/bold] {ts_path}")
        else:
            console.print("[bold]Tools:[/bold] default (bundled)")
        return

    if reset_dockerfile:
        from wable.config import reset_dockerfile as _reset_dockerfile

        _reset_dockerfile(provider_name)
        console.print("[green]Dockerfile reset to default.[/green]")
        return

    if reset_tools_script:
        from wable.config import reset_tools_script as _reset_tools_script

        _reset_tools_script(provider_name)
        console.print("[green]Tools script reset to default.[/green]")
        return

    if tools_script:
        from wable.config import set_custom_tools_script

        set_custom_tools_script(tools_script, provider=provider_name)
        console.print(f"[green]Custom tools script set:[/green] {tools_script}")
        console.print("[dim]Run 'wable build' to rebuild with the new tools.[/dim]")
        return

    if dockerfile:
        from wable.config import set_custom_dockerfile

        warnings_list = set_custom_dockerfile(dockerfile, provider=provider_name)
        console.print(f"[green]Custom Dockerfile set:[/green] {dockerfile}")
        for w in warnings_list:
            console.print(f"  [yellow]Warning:[/yellow] {w}")
        console.print(
            "[dim]Run 'wable build' to rebuild with the new Dockerfile.[/dim]"
        )
        return

    # Validate GCP-only options
    if cpu is not None and provider_name == "aws":
        raise typer.BadParameter(
            "--cpu is only supported for GCP Cloud Run. AWS Lambda CPU is tied to memory allocation."
        )

    changes = []

    if memory is not None:
        cfg.setdefault(backend_key, {})["runtime_memory"] = memory
        changes.append(f"memory: {memory}MB")

    if cpu is not None:
        cfg.setdefault(backend_key, {})["runtime_cpu"] = cpu
        changes.append(f"cpu: {cpu}")

    if timeout is not None:
        cfg.setdefault(backend_key, {})["runtime_timeout"] = timeout
        changes.append(f"timeout: {timeout}s")

    if workers is not None:
        cfg.setdefault(backend_key, {})["max_workers"] = workers
        changes.append(f"workers: {workers}")

    if log_level is not None:
        cfg.setdefault("lithops", {})["log_level"] = log_level
        changes.append(f"log_level: {log_level}")

    if not changes:
        console.print(
            "[yellow]No changes specified. Use --help to see options.[/yellow]"
        )
        console.print("[dim]Tip: Use --show to view current configuration[/dim]")
        return

    # Save updated config
    write_lithops_config(cfg, provider_name)

    console.print("[green]Configuration updated:[/green]")
    for change in changes:
        console.print(f"  • {change}")

    console.print(
        f"\n[cyan]Config saved to:[/cyan] {lithops_config_file(provider_name)}"
    )
    console.print(
        "[dim]Note: Changes will apply to new deployments. Redeploy runtime if needed.[/dim]"
    )


@app.command()
def init(
    id: str = typer.Option(
        None,
        "--id",
        "-i",
        help="GCP project ID (required for GCP) or AWS account ID (optional, informational)",
    ),
    region: str = typer.Option(
        None,
        "--region",
        "-r",
        help="Cloud region (uses provider default if not specified)",
    ),
    bucket: str = typer.Option(
        "", "--bucket", "-b", help="Bucket name (auto-generated if not specified)"
    ),
    profile: str = typer.Option(
        None,
        "--profile",
        help="AWS shared credentials profile (AWS only; saved in state and reused by build/clean)",
    ),
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    ctx: typer.Context = typer.Context,
) -> dict:
    """Provision cloud resources and configure Lithops."""
    provider = _resolve_provider(provider, gcp, aws, ctx)
    provider_name = provider.value

    if profile and provider_name != "aws":
        raise typer.BadParameter("--profile is AWS-only; use it with --aws")

    if provider_name == "gcp" and not id:
        raise typer.BadParameter("--id (GCP project ID) is required for --gcp")

    if not bucket:
        bucket = f"wable-{uuid.uuid4().hex[:8]}"

    console.print(
        f"[bold]Initializing wable[/bold] (provider=[cyan]{provider_name}[/cyan])"
    )
    if id:
        console.print(f"  id     : [cyan]{id}[/cyan]")
    console.print(f"  region : [cyan]{region}[/cyan]")
    console.print(f"  bucket : [cyan]{bucket}[/cyan]")
    if profile:
        console.print(f"  profile: [cyan]{profile}[/cyan]")

    provider = _load_provider(provider_name)

    try:
        with console.status(f"[bold cyan]Provisioning {provider_name} resources..."):
            init_kwargs = {"profile": profile} if provider_name == "aws" else {}
            state = provider.init(
                project_id=id, region=region, bucket_name=bucket, **init_kwargs
            )
    except Exception as exc:
        raise typer.Exit(f"Terraform provisioning failed: {exc}")

    save_state(state, provider_name)
    lithops_cfg = provider.lithops_config(state)
    write_lithops_config(lithops_cfg, provider_name)

    console.print("\n[green]Done.[/green] Resources provisioned.")
    console.print(f"  bucket  : [cyan]{state['bucket_name']}[/cyan]")
    if state.get("repository_url"):
        console.print(f"  registry: [cyan]{state['repository_url']}[/cyan]")
    console.print(f"  lithops : [cyan]{lithops_config_file(provider_name)}[/cyan]")
    console.print(
        "\nNext: run [bold]wable build[/bold] to build and push the container runtime."
    )


@app.command()
def build(
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    ctx: typer.Context = typer.Context,
):
    """Build and push the container runtime image to the registry."""
    provider = _resolve_provider(provider, gcp, aws, ctx)

    import subprocess

    docker_running = False
    try:
        subprocess.run(["docker", "info"], check=True, capture_output=True, timeout=5)
        docker_running = True
    except (
        subprocess.CalledProcessError,
        FileNotFoundError,
        subprocess.TimeoutExpired,
    ):
        pass

    if not docker_running:
        console.print(
            "[red]Docker is not running or not accessible.[/red] Please start Docker and try again."
        )
        raise typer.Exit(1)

    provider_name = provider.value
    state = _load_state_required(provider_name)
    provider, _ = _get_provider_config(state, provider_name)

    from wable.config import (
        custom_dockerfile_path,
        custom_tools_script_path,
        get_dockerfile_dir,
    )

    docker_dir = get_dockerfile_dir(provider_name)

    df_path = custom_dockerfile_path(provider_name)
    ts_path = custom_tools_script_path(provider_name)

    console.print(
        f"[bold]Building runtime image[/bold] (provider=[cyan]{provider_name}[/cyan])"
    )
    if df_path.exists():
        console.print(f"  dockerfile : [cyan]{df_path}[/cyan]")
    elif ts_path.exists():
        console.print(f"  tools      : [cyan]{ts_path}[/cyan]")
    else:
        console.print("  tools      : default (bundled)")

    try:
        with console.status(
            f"[bold cyan]Building runtime image for {provider_name}..."
        ):
            image_url = provider.build_image(state, docker_dir=docker_dir)
    except NotImplementedError as exc:
        raise typer.Exit(str(exc))
    except Exception:
        console.print_exception()
        raise typer.Exit(1)

    console.print(f"  image   : [cyan]{image_url}[/cyan]")

    state["runtime_image"] = image_url
    save_state(state, provider_name)
    write_lithops_config(provider.lithops_config(state), provider_name)

    console.print(
        "[green]Done.[/green] Runtime image pushed and Lithops config updated."
    )


@app.command()
def deploy(
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    force: bool = typer.Option(
        False, "--force", "-f", help="Force redeploy even if runtime exists"
    ),
    ctx: typer.Context = typer.Context,
):
    """Deploy the Lithops runtime to the cloud."""
    provider = _resolve_provider(provider, gcp, aws, ctx)
    provider_name = provider.value
    state = _load_state_required(provider_name)

    if not state.get("runtime_image"):
        raise typer.Exit(
            "No runtime image found. Run 'wable build' first to build and push the runtime image."
        )

    console.print(
        f"[bold]Deploying runtime[/bold] (provider=[cyan]{provider_name}[/cyan])"
    )

    provider, lithops_cfg = _get_provider_config(state, provider_name)

    _deploy_runtime(lithops_cfg, state, provider_name, force=force)


@app.command()
def run(
    cmd: str = typer.Option(
        ...,
        "--cmd",
        "-c",
        help="Command template. Use {INPUT} as placeholder for chunk path.",
    ),
    input_file: Path = typer.Option(
        None, "--input", "-i", exists=True, help="Input file to split across workers"
    ),
    lines_per_chunk: int = typer.Option(
        100, "--split", "-s", help="Number of lines per chunk"
    ),
    no_split: Path = typer.Option(
        None,
        "--no-split",
        exists=True,
        help="File to broadcast to all workers without splitting",
    ),
    workers: int = typer.Option(
        None,
        "--workers",
        "-w",
        help="Concurrent workers for this run (alias of --max-workers)",
    ),
    max_workers: int = typer.Option(
        None,
        "--max-workers",
        help="Cap concurrent invocations (lithops max_workers; the client invoke pool equals it). Lower on thin uplinks.",
    ),
    output_file: Path = typer.Option(
        None, "--output", "-o", help="Write aggregated output to file"
    ),
    no_cleanup: bool = typer.Option(
        False,
        "--no-cleanup",
        help="Skip cleanup of wable chunk files and Lithops cloudobjects after the run",
    ),
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    ctx: typer.Context = typer.Context,
):
    """Execute a command across parallel cloud workers.

    Use {INPUT} as placeholder for the split chunk path.
    Use {NOSPLIT} as placeholder for the broadcast file path.
    """
    INLINE_THRESHOLD = 5 * 1024 * 1024

    provider = _resolve_provider(provider, gcp, aws, ctx)
    provider_name = provider.value

    if no_split and not input_file:
        console.print(
            "[red]--no-split requires --input. Use --no-split to broadcast a secondary file to all workers.[/red]"
        )
        raise typer.Exit(1)

    state = _load_state_required(provider_name)
    provider, lithops_cfg = _get_provider_config(state, provider_name)
    worker_cap = max_workers or workers
    if worker_cap:
        backend_key = "gcp_cloudrun" if provider_name == "gcp" else "aws_lambda"
        lithops_cfg.setdefault(backend_key, {})["max_workers"] = worker_cap

    from wable.core.runtime import ensure_runtime_deployed

    if not ensure_runtime_deployed(lithops_cfg):
        console.print(
            "[red]Runtime not deployed. Run 'wable deploy' first to deploy the runtime.[/red]"
        )
        raise typer.Exit(1)

    chunks: list[bytes] | None = None
    chunk_keys: list[str] | None = None
    nosplit_data: bytes | None = None
    used_bucket = False

    if no_split:
        nosplit_data = read_file_bytes(no_split)
        console.print(
            f"[bold]Broadcasting[/bold] [cyan]{no_split}[/cyan] to all workers ({{NOSPLIT}})"
        )

    if input_file:
        console.print(
            f"[bold]Splitting[/bold] [cyan]{input_file}[/cyan] ({lines_per_chunk} lines/chunk)"
        )
        try:
            local_chunks = split_file(input_file, lines_per_chunk)
        except Exception as exc:
            raise typer.Exit(f"Failed to split file: {exc}")
        total_size = sum(len(c) for c in local_chunks)
        if total_size < INLINE_THRESHOLD:
            console.print(f"  chunks  : [cyan]{len(local_chunks)}[/cyan] (inline)")
            chunks = local_chunks
        else:
            console.print(
                f"  chunks  : [cyan]{len(local_chunks)}[/cyan] (bucket fallback, {total_size // 1024}KB)"
            )
            try:
                _, chunk_keys = split_and_upload(
                    input_file=input_file,
                    lines_per_chunk=lines_per_chunk,
                    bucket_name=state["bucket_name"],
                    config=lithops_cfg,
                )
            except Exception as exc:
                raise typer.Exit(f"Failed to upload chunks: {exc}")
            used_bucket = True
    else:
        console.print("[bold]Running[/bold] single command on 1 worker")

    console.print(f"  cmd     : [dim]{cmd}[/dim]\n")

    try:
        # _worker is pickled by value (see core/runner.py) — no module bundle is
        # uploaded; job payloads are a few KB of code + data, not ~12MB of deps.
        run_command(
            cmd=cmd,
            output_file=output_file,
            config=lithops_cfg,
            chunks=chunks,
            bucket_name=state["bucket_name"] if used_bucket else None,
            chunk_keys=chunk_keys,
            nosplit_data=nosplit_data,
            no_cleanup=no_cleanup,
        )
    finally:
        if used_bucket and not no_cleanup and chunk_keys:
            keys_to_delete = list(set(chunk_keys))
            delete_chunks(state["bucket_name"], keys_to_delete, config=lithops_cfg)

    if output_file:
        console.print(
            f"\n[green]Output saved \u2192[/green] [cyan]{output_file}[/cyan]"
        )


@app.command()
def clean(
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    deployments: bool = typer.Option(
        False,
        "--deployments",
        help="Only clean up Lithops worker services, not all infrastructure.",
    ),
    data: bool = typer.Option(
        False,
        "--data",
        help="Clean ALL data from AWS S3 or GCP bucket (chunks, metadata, results).",
    ),
    ctx: typer.Context = typer.Context,
):
    """Destroy provisioned cloud resources. Use --deployments to only remove Lithops worker services. Use --data to clean the storage bucket."""
    provider = _resolve_provider(provider, gcp, aws, ctx)
    provider_name = provider.value
    state = _load_state_required(provider_name)
    provider = _load_provider(provider_name)

    if deployments:
        console.print(
            f"[bold]Cleaning worker jobs[/bold] (provider=[cyan]{provider_name}[/cyan])"
        )
        lithops_cfg = provider.lithops_config(state)

        try:
            with console.status(
                f"[bold cyan]Cleaning up {provider_name} worker jobs..."
            ):
                deleted = provider.cleanup_jobs(lithops_cfg)
            if deleted > 0:
                if "service_name" in state:
                    del state["service_name"]
                    save_state(state, provider_name)
                console.print(f"[green]Done.[/green] Deleted {deleted} service(s).")
            else:
                console.print("[yellow]No wable runtime services found.[/yellow]")
        except Exception as exc:
            raise typer.Exit(f"Worker cleanup failed: {exc}")
        return

    if data:
        console.print(
            f"[bold]Cleaning storage bucket data[/bold] (provider=[cyan]{provider_name}[/cyan])"
        )
        try:
            with console.status("[bold cyan]Cleaning storage bucket data..."):
                provider.clean_data(state)
            console.print(
                "[green]Done.[/green] All bucket data cleaned (chunks, metadata, results)."
            )
        except Exception as exc:
            raise typer.Exit(f"Bucket cleanup failed: {exc}")
        return

    typer.confirm("This will destroy all provisioned resources. Continue?", abort=True)
    console.print(
        f"[bold]Destroying resources[/bold] (provider=[cyan]{provider_name}[/cyan])"
    )

    try:
        with console.status(f"[bold cyan]Destroying {provider_name} resources..."):
            provider.clean(state)
    except Exception as exc:
        raise typer.Exit(f"Terraform destroy failed: {exc}")

    delete_state(provider_name)
    console.print("[green]Done.[/green] All resources destroyed.")


@app.command()
def status(
    gcp: bool = typer.Option(False, "--gcp", help="Use GCP provider"),
    aws: bool = typer.Option(False, "--aws", help="Use AWS provider"),
    provider: Annotated[
        ProviderType | None,
        typer.Option("--provider", help="Cloud provider (defaults to --gcp or --aws)"),
    ] = None,
    ctx: typer.Context = typer.Context,
):
    """Check the status of the deployed runtime."""
    provider = _resolve_provider(provider, gcp, aws, ctx)
    provider_name = provider.value
    state = _load_state_required(provider_name)
    provider_obj, lithops_cfg = _get_provider_config(state, provider_name)

    console.print(
        f"[bold]Runtime status[/bold] (provider=[cyan]{provider_name}[/cyan])"
    )

    if not state.get("runtime_image"):
        console.print("  image   : [red]Not built[/red]")
        console.print(
            "\n[yellow]Run 'wable build' to build the runtime image.[/yellow]"
        )
        return

    console.print(f"  image   : [green]{state['runtime_image']}[/green]")
    if provider_obj.check_runtime_exists(state, lithops_cfg):
        console.print("  runtime : [green]Deployed and active[/green]")
    else:
        console.print("  runtime : [red]Not deployed[/red]")
        console.print("\n[yellow]Run 'wable deploy' to deploy the runtime.[/yellow]")
