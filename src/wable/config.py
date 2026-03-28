import json
import shutil
import tempfile
from pathlib import Path

import yaml

from .core.utils import get_package_dir

WABLE_DIR = Path.home() / ".wable"
STATE_FILE = WABLE_DIR / "state.json"
LITHOPS_CONFIG_FILE = Path.home() / ".lithops" / "config"
CUSTOM_DOCKERFILE = WABLE_DIR / "Dockerfile"
CUSTOM_TOOLS_SCRIPT = WABLE_DIR / "tools.sh"
_BUNDLED_DOCKER_DIR = get_package_dir("docker")

_ZIP_NAMES = {
    "aws": "lithops_lambda.zip",
    "gcp": "lithops_cloudrun.zip",
}


def _load_all_state() -> dict:
    """Load all state (all providers). Returns empty dict if no state file exists."""
    if not STATE_FILE.exists():
        return {}
    return json.loads(STATE_FILE.read_text())


def _save_all_state(all_state: dict) -> None:
    """Save all state (all providers)."""
    WABLE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(all_state, indent=2))


def save_state(state: dict, provider: str) -> None:
    """Save state for a specific provider, preserving other providers' state."""
    all_state = _load_all_state()
    all_state[provider] = state
    _save_all_state(all_state)


def load_state(provider: str) -> dict:
    """Load state for a specific provider."""
    all_state = _load_all_state()
    if provider not in all_state:
        raise FileNotFoundError(
            f"No wable state found for provider '{provider}'. Run 'wable init --provider {provider}' first."
        )
    return all_state[provider]


def delete_state(provider: str) -> None:
    """Delete state for a specific provider."""
    all_state = _load_all_state()
    if provider in all_state:
        del all_state[provider]
        _save_all_state(all_state)


def write_lithops_config(config: dict) -> None:
    LITHOPS_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing: dict = {}
    if LITHOPS_CONFIG_FILE.exists():
        existing = yaml.safe_load(LITHOPS_CONFIG_FILE.read_text()) or {}
    existing.update(config)
    LITHOPS_CONFIG_FILE.write_text(yaml.dump(existing, default_flow_style=False))


def read_lithops_config() -> dict:
    if not LITHOPS_CONFIG_FILE.exists():
        return {}
    return yaml.safe_load(LITHOPS_CONFIG_FILE.read_text()) or {}


def load_lithops_config() -> dict:
    """Load Lithops configuration from the standard location."""
    config = read_lithops_config()
    if not config:
        raise FileNotFoundError(
            "No Lithops config found. Run `wable init` and `wable build` first."
        )
    return config


_REQUIRED_MARKERS = {
    "gcp": [
        ("lithops[gcp]", "pip install"),
        ("gunicorn", "pip install"),
        ("lithops_cloudrun.zip", "COPY"),
        ("gunicorn", "CMD"),
    ],
    "aws": [
        ("lithops[aws]", "pip install"),
        ("awslambdaric", "pip install"),
        ("lithops_lambda.zip", "COPY"),
        ("awslambdaric", "ENTRYPOINT"),
    ],
}


def set_custom_dockerfile(src: Path, provider: str = "gcp") -> list[str]:
    """Copy a user Dockerfile to ~/.wable/Dockerfile. Returns a list of warnings."""
    warnings: list[str] = []
    content = src.read_text()
    for keyword, context in _REQUIRED_MARKERS[provider]:
        if keyword not in content:
            warnings.append(f"Missing '{keyword}' ({context}) — the Lithops runtime may not work correctly")
    WABLE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, CUSTOM_DOCKERFILE)
    return warnings


def reset_dockerfile() -> None:
    """Remove the custom Dockerfile so the bundled default is used."""
    CUSTOM_DOCKERFILE.unlink(missing_ok=True)


def set_custom_tools_script(src: Path) -> None:
    """Copy a user tools script to ~/.wable/tools.sh."""
    WABLE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, CUSTOM_TOOLS_SCRIPT)


def reset_tools_script() -> None:
    """Remove the custom tools script so the bundled default is used."""
    CUSTOM_TOOLS_SCRIPT.unlink(missing_ok=True)


def get_dockerfile_dir(provider: str = "gcp") -> Path:
    """Return the directory to use as Docker build context.

    Priority:
    1. Custom Dockerfile (power user) — uses their Dockerfile as-is.
    2. Custom tools script — bundled Dockerfile + user's tools.sh.
    3. Default — bundled docker/ directory with default tools.sh.
    """
    if CUSTOM_DOCKERFILE.exists():
        build_dir = Path(tempfile.mkdtemp(prefix="wable-build-"))
        shutil.copy2(CUSTOM_DOCKERFILE, build_dir / "Dockerfile")
        zip_name = _ZIP_NAMES.get(provider, "lithops_cloudrun.zip")
        shutil.copy2(_BUNDLED_DOCKER_DIR / zip_name, build_dir / zip_name)
        return build_dir

    if CUSTOM_TOOLS_SCRIPT.exists():
        build_dir = Path(tempfile.mkdtemp(prefix="wable-build-"))
        provider_dockerfile = f"Dockerfile.{provider}"
        shutil.copy2(_BUNDLED_DOCKER_DIR / provider_dockerfile, build_dir / "Dockerfile")
        zip_name = _ZIP_NAMES.get(provider, "lithops_cloudrun.zip")
        shutil.copy2(_BUNDLED_DOCKER_DIR / zip_name, build_dir / zip_name)
        shutil.copy2(CUSTOM_TOOLS_SCRIPT, build_dir / "tools.sh")
        return build_dir

    return _BUNDLED_DOCKER_DIR
