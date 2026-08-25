import hashlib
import shutil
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


def terraform_workdir(provider: str) -> Path:
    """Stable per-provider Terraform working directory under WABLE_DIR.

    Terraform state lives here rather than inside the installed package, so
    `wable clean` can find the state from `wable init` even after the package
    is reinstalled or upgraded. Module files are copied from the package on
    each call; an existing terraform.tfstate in the workdir is never
    overwritten.
    """
    from wable.config import WABLE_DIR

    src = get_package_dir(f"terraform/{provider}")
    dst = WABLE_DIR / "terraform" / provider
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.suffix == ".tf" or f.name == ".terraform.lock.hcl":
            shutil.copy2(f, dst / f.name)
    # Older versions wrote state into the package dir; adopt it if the
    # workdir has none so existing deployments can still be destroyed.
    legacy_state = src / "terraform.tfstate"
    if legacy_state.exists() and not (dst / "terraform.tfstate").exists():
        shutil.copy2(legacy_state, dst / "terraform.tfstate")
    return dst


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
