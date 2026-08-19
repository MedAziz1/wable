import hashlib
from enum import Enum
from importlib import resources
from pathlib import Path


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


def image_tag(*paths) -> str:
    """Short content hash of the runtime build inputs, used as the image tag.

    Same build inputs produce the same tag, so Lithops' name-based runtime
    check can tell an unchanged image apart from a rebuilt one.
    """
    h = hashlib.sha256()
    for path in paths:
        path = Path(path)
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:12]
