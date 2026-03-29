"""Runtime management functionality for Wable."""

import logging

from .utils import DeployStatus

logger = logging.getLogger(__name__)


def _get_runtime_config(config: dict) -> tuple[str, str, dict]:
    """Extract backend and runtime configuration. Returns (backend_name, runtime_name, backend_config)."""
    backend_name = config['lithops']['backend']
    backend_config = config.get(backend_name, {})
    runtime_name = backend_config.get('runtime')
    return backend_name, runtime_name, backend_config


def check_runtime_exists(config: dict) -> bool:
    """Check if the Lithops runtime is deployed."""
    try:
        backend_name, runtime_name, backend_config = _get_runtime_config(config)
        if not runtime_name:
            return False

        from lithops import FunctionExecutor
        from lithops.version import __version__
        
        fexec = FunctionExecutor(config=config)
        memory = backend_config.get('runtime_memory', 256)
        runtime_key = fexec.compute_handler.get_runtime_key(runtime_name, memory, __version__)
        runtime_meta = fexec.internal_storage.get_runtime_meta(runtime_key)
        return runtime_meta is not None
    except Exception:
        return False


def deploy_runtime(config: dict) -> tuple:
    """Deploy the Lithops runtime. Returns (DeployStatus, service_name)."""
    backend_name, runtime_name, backend_config = _get_runtime_config(config)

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
        logger.exception("Failed to deploy runtime")
        return DeployStatus.FAILED, None


def ensure_runtime_deployed(config: dict) -> None:
    """Ensure runtime is deployed, raise error if not."""
    if not check_runtime_exists(config):
        raise RuntimeError(
            "Runtime not deployed. Run 'wable deploy' first to deploy the runtime."
        )
