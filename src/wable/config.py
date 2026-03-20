import json
from pathlib import Path

import yaml

WABLE_DIR = Path.home() / ".wable"
STATE_FILE = WABLE_DIR / "state.json"
LITHOPS_CONFIG_FILE = Path.home() / ".lithops" / "config"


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
