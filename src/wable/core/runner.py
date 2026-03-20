from pathlib import Path

from .gcp_runner import run_command_gcp


def run_command(
    cmd: str,
    gcs_paths: list[str] | None,
    output_file: Path | None,
    config: dict | None = None,
) -> None:
    if not config:
        raise ValueError("Config is required")
    
    # Extract configuration
    backend_name = config['lithops']['backend']
    backend_config = config.get(backend_name, {})
    runtime_image = backend_config.get('runtime')
    
    if not runtime_image:
        raise ValueError("Runtime image not found in config")
    
    # Get GCP project and region from config
    project_id = config['gcp']['project_name']
    region = config['gcp']['region']
    
    # Use GCP-specific runner
    run_command_gcp(
        cmd=cmd,
        gcs_paths=gcs_paths,
        output_file=str(output_file) if output_file else None,
        runtime_image=runtime_image,
        project_id=project_id,
        region=region
    )
