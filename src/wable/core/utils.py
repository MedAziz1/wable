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

    Works both during development (project root) and when installed as a package (site-packages).
    """
    pkg_root = Path(resources.files("wable").parent)
    pkg_path = pkg_root / subdir
    if pkg_path.exists():
        return pkg_path
    dev_path = pkg_root.parent / subdir
    if dev_path.exists():
        return dev_path
    return pkg_path
