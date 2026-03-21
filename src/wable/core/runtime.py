"""Runtime management functionality for Wable."""


def _patch_gcp_cloudrun_backend():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun
        
        def patched_format_image_name(self, runtime_name):
            """
            Formats GCR/Artifact Registry image name from runtime name
            Supports both GCR (gcr.io) and Artifact Registry (pkg.dev)
            """
            if 'pkg.dev' not in runtime_name:
                country = self.region.split('-')[0]
                return f'{country}.pkg.dev/{self.project_name}/{runtime_name}'
            else:
                return runtime_name
        
        # Apply the patch
        cloudrun.GCPCloudRunBackend._format_image_name = patched_format_image_name
        
    except ImportError:
        # Lithops not installed or different version
        pass


def check_runtime_exists(config: dict) -> bool:
    """Check if the Lithops runtime is deployed."""
    try:
        # Create a FunctionExecutor to check runtime
        from lithops import FunctionExecutor
        fexec = FunctionExecutor(config=config)
        # Try to get runtime info - this will fail if runtime doesn't exist
        runtime_info = fexec.compute_handler.get_runtime_info()
        return runtime_info is not None
    except Exception:
        return False


def deploy_runtime(config: dict) -> None:
    """Deploy the Lithops runtime."""
    # Apply monkey patch for Artifact Registry support
    _patch_gcp_cloudrun_backend()
    
    from lithops import FunctionExecutor
    
    fexec = FunctionExecutor(config=config)
    
    # Get runtime parameters from config
    backend_name = config['lithops']['backend']
    # Backend config is at the top level, not nested under 'lithops'
    backend_config = config.get(backend_name, {})
    
    runtime_name = backend_config.get('runtime')
    if not runtime_name:
        raise ValueError(f"Runtime not found in config for backend {backend_name}")
    
    memory = backend_config.get('runtime_memory', 256)
    timeout = backend_config.get('runtime_timeout', 540)
    
    fexec.compute_handler.deploy_runtime(
        runtime_name=runtime_name,
        memory=memory,
        timeout=timeout
    )


def ensure_runtime_deployed(config: dict) -> None:
    """Ensure runtime is deployed, raise error if not."""
    if not check_runtime_exists(config):
        raise RuntimeError(
            "Runtime not deployed. Run 'wable deploy' first to deploy the runtime."
        )
