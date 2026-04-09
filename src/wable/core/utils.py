from enum import Enum
from pathlib import Path
from importlib import resources


class DeployStatus(Enum):
    """Status of runtime deployment operations."""

    DEPLOYED = "deployed"
    ALREADY_EXISTS = "already_exists"
    FAILED = "failed"


def get_package_dir(subdir: str) -> Path:
    """Get path to package data directory (terraform, docker, config).

    Works both during development and when installed as a package.
    """
    return Path(resources.files("wable")) / subdir
