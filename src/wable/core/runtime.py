"""Runtime management functionality for Wable."""

from .deploy_status import DeployStatus


class DeploymentTracker:
    """Simple class to track deployment status."""
    def __init__(self):
        self.status = DeployStatus.DEPLOYED
    
    def set_status(self, status: DeployStatus):
        self.status = status
    
    def get_status(self) -> DeployStatus:
        return self.status


def _patch_gcp_cloudrun_backend():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun
        
        # Create tracker instance
        tracker = DeploymentTracker()
        
        def patched_format_image_name(self, runtime_name):
            """
            Formats GCR/Artifact Registry image name from runtime name
            Supports both GCR (gcr.io) and Artifact Registry (pkg.dev)
            """
            if 'pkg.dev' not in runtime_name:
                country = self.region.split('-')[0]
                result = f'{country}.pkg.dev/{self.project_name}/{runtime_name}'
            else:
                result = runtime_name
            return result

        original_deploy_runtime = cloudrun.GCPCloudRunBackend.deploy_runtime

        def patched_deploy_runtime(self, runtime_name, memory, timeout):
            try:
                tracker.set_status(DeployStatus.DEPLOYED)
                result = original_deploy_runtime(self, runtime_name, memory, timeout)
                return result
            except Exception as exc:
                error_str = str(exc).lower()
                if any(token in error_str for token in ('409', 'already exists', 'conflict', 'alreadyexists')):
                    print(f"Runtime already exists: {runtime_name}")
                    tracker.set_status(DeployStatus.ALREADY_EXISTS)
                    return
                if any(token in error_str for token in ('503', 'service unavailable', 'unable to extract metadata')):
                    from .cloudrun_utils import check_service_exists_by_image
                    if check_service_exists_by_image(self.project_name, self.region, runtime_name):
                        print(f"Runtime already exists: {runtime_name}")
                        tracker.set_status(DeployStatus.ALREADY_EXISTS)
                        return
                tracker.set_status(DeployStatus.FAILED)
                raise

        cloudrun.GCPCloudRunBackend._format_image_name = patched_format_image_name
        cloudrun.GCPCloudRunBackend.deploy_runtime = patched_deploy_runtime
        
        # Store the tracker instance
        _patch_gcp_cloudrun_backend.tracker = tracker
        
    except ImportError:
        _patch_gcp_cloudrun_backend.tracker = DeploymentTracker()
        _patch_gcp_cloudrun_backend.tracker.set_status(DeployStatus.FAILED)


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
    # Apply monkey patch for Artifact Registry support
    _patch_gcp_cloudrun_backend()
    
    from lithops import FunctionExecutor
    
    fexec = FunctionExecutor(config=config)
    
    # Get runtime parameters from config
    backend_name = config['lithops']['backend']
    backend_config = config.get(backend_name, {})
    
    runtime_name = backend_config.get('runtime')
    if not runtime_name:
        raise ValueError(f"Runtime not found in config for backend {backend_name}")
    
    memory = backend_config.get('runtime_memory', 256)
    timeout = backend_config.get('runtime_timeout', 540)
    
    try:
        from lithops.version import __version__
        runtime_meta = fexec.compute_handler.deploy_runtime(
            runtime_name=runtime_name,
            memory=memory,
            timeout=timeout
        )
        status = getattr(_patch_gcp_cloudrun_backend, 'tracker', DeploymentTracker()).get_status()

        if runtime_meta is None and status == DeployStatus.ALREADY_EXISTS:
            try:
                runtime_meta = fexec.compute_handler.backend._generate_runtime_meta(runtime_name, memory)
            except Exception:
                runtime_meta = None

        runtime_key = fexec.compute_handler.get_runtime_key(runtime_name, memory, __version__)
        service_name = runtime_key.split('/')[-1]

        if runtime_meta is not None:
            runtime_meta['runtime_timeout'] = timeout
            fexec.internal_storage.put_runtime_meta(runtime_key, runtime_meta)

        return status, service_name
    except Exception:
        return DeployStatus.FAILED, None


def ensure_runtime_deployed(config: dict) -> None:
    """Ensure runtime is deployed, raise error if not."""
    if not check_runtime_exists(config):
        raise RuntimeError(
            "Runtime not deployed. Run 'wable deploy' first to deploy the runtime."
        )
