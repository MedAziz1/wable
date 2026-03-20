"""Runtime management functionality for Wable."""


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
