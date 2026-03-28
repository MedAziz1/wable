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
    # resources.files('wable') gives us the package directory
    # Parent directories are accessible in both dev and packaged environments
    return Path(resources.files('wable').parent.parent / subdir)
