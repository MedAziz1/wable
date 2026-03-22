"""Runtime management functionality for Wable."""

from .deploy_status import DeployStatus


def _patch_gcp_cloudrun_backend():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun

        def patched_format_image_name(self, runtime_name):
            if 'pkg.dev' not in runtime_name:
                country = self.region.split('-')[0]
                result = f'{country}.pkg.dev/{self.project_name}/{runtime_name}'
            else:
                result = runtime_name
            return result

        cloudrun.GCPCloudRunBackend._format_image_name = patched_format_image_name

    except ImportError:
        pass


def check_runtime_exists(config: dict) -> bool:
    """Check if the Lithops runtime is deployed via Cloud Run SDK."""
    try:
        backend_name = config['lithops']['backend']
        backend_config = config.get(backend_name, {})
        runtime_name = backend_config.get('runtime')
        if not runtime_name:
            return False
        gcp_config = config.get('gcp', {})
        project_name = gcp_config.get('project_name')
        region = gcp_config.get('region')
        if not project_name or not region:
            return False
        from .cloudrun_utils import check_service_exists_by_image
        return check_service_exists_by_image(project_name, region, runtime_name)
    except Exception:
        return False


def deploy_runtime(config: dict) -> tuple:
    """Deploy the Lithops runtime. Returns (DeployStatus, service_name)."""
    _patch_gcp_cloudrun_backend()

    backend_name = config['lithops']['backend']
    backend_config = config.get(backend_name, {})

    runtime_name = backend_config.get('runtime')
    if not runtime_name:
        raise ValueError(f"Runtime not found in config for backend {backend_name}")

    if check_runtime_exists(config):
        return DeployStatus.ALREADY_EXISTS, None

    from lithops import FunctionExecutor
    from lithops.version import __version__

    memory = backend_config.get('runtime_memory', 256)
    timeout = backend_config.get('runtime_timeout', 540)

    try:
        fexec = FunctionExecutor(config=config)
        runtime_meta = fexec.compute_handler.deploy_runtime(
            runtime_name=runtime_name,
            memory=memory,
            timeout=timeout,
        )

        runtime_key = fexec.compute_handler.get_runtime_key(runtime_name, memory, __version__)
        service_name = runtime_key.split('/')[-1]

        if runtime_meta is not None:
            runtime_meta['runtime_timeout'] = timeout
            fexec.internal_storage.put_runtime_meta(runtime_key, runtime_meta)

        return DeployStatus.DEPLOYED, service_name
    except Exception:
        return DeployStatus.FAILED, None


def ensure_runtime_deployed(config: dict) -> None:
    """Ensure runtime is deployed, raise error if not."""
    if not check_runtime_exists(config):
        raise RuntimeError(
            "Runtime not deployed. Run 'wable deploy' first to deploy the runtime."
        )
