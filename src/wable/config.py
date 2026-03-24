import json
import shutil
import tempfile
from pathlib import Path

import yaml

WABLE_DIR = Path.home() / ".wable"
STATE_FILE = WABLE_DIR / "state.json"
LITHOPS_CONFIG_FILE = Path.home() / ".lithops" / "config"
CUSTOM_DOCKERFILE = WABLE_DIR / "Dockerfile"
_BUNDLED_DOCKER_DIR = Path(__file__).parent.parent.parent / "docker"


def save_state(state: dict) -> None:
    WABLE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


def load_state() -> dict:
    if not STATE_FILE.exists():
        raise FileNotFoundError(
            "No wable state found. Run `wable init` first."
        )
    return json.loads(STATE_FILE.read_text())


def delete_state() -> None:
    if STATE_FILE.exists():
        STATE_FILE.unlink()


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


_REQUIRED_MARKERS = [
    ("lithops", "pip install"),
    ("gunicorn", "pip install"),
    ("lithops_cloudrun.zip", "COPY"),
    ("gunicorn", "CMD"),
]


def set_custom_dockerfile(src: Path) -> list[str]:
    """Copy a user Dockerfile to ~/.wable/Dockerfile. Returns a list of warnings."""
    warnings: list[str] = []
    content = src.read_text()
    for keyword, context in _REQUIRED_MARKERS:
        if keyword not in content:
            warnings.append(f"Missing '{keyword}' ({context}) — the Lithops runtime may not work correctly")
    WABLE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, CUSTOM_DOCKERFILE)
    return warnings


def reset_dockerfile() -> None:
    """Remove the custom Dockerfile so the bundled default is used."""
    if CUSTOM_DOCKERFILE.exists():
        CUSTOM_DOCKERFILE.unlink()


def get_dockerfile_dir(provider: str = "gcp") -> Path:
    """Return the directory to use as Docker build context.

    If a custom Dockerfile exists in ~/.wable/, creates a temp dir with
    that Dockerfile plus the required lithops zip file for the provider.
    Otherwise returns the bundled docker/ directory.
    """
    if not CUSTOM_DOCKERFILE.exists():
        return _BUNDLED_DOCKER_DIR

    build_dir = Path(tempfile.mkdtemp(prefix="wable-build-"))
    shutil.copy2(CUSTOM_DOCKERFILE, build_dir / "Dockerfile")
    
    # Copy the appropriate lithops zip file based on provider
    if provider == "aws":
        zip_src = _BUNDLED_DOCKER_DIR / "lithops_lambda.zip"
        zip_dst = build_dir / "lithops_lambda.zip"
    else:
        zip_src = _BUNDLED_DOCKER_DIR / "lithops_cloudrun.zip"
        zip_dst = build_dir / "lithops_cloudrun.zip"
    
    if zip_src.exists():
        shutil.copy2(zip_src, zip_dst)
    return build_dir
