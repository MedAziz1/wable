import json
import subprocess
from pathlib import Path

from .base import Provider

TERRAFORM_DIR = Path(__file__).parent.parent.parent.parent / "terraform"
DOCKER_DIR = Path(__file__).parent.parent.parent.parent / "docker"
IMAGE_NAME = "wable-runtime"
IMAGE_TAG = "latest"


class GCPProvider(Provider):
    def init(self, project_id: str, region: str, bucket_name: str) -> dict:
        tf_vars = {
            "project_id": project_id,
            "region": region,
        }
        if bucket_name:
            tf_vars["bucket_name"] = bucket_name

        var_args = []
        for k, v in tf_vars.items():
            var_args += ["-var", f"{k}={v}"]

        _tf(["init", "-input=false"], cwd=TERRAFORM_DIR)
        _tf(["apply", "-auto-approve", "-input=false"] + var_args, cwd=TERRAFORM_DIR)

        outputs = _tf_outputs(TERRAFORM_DIR)
        return {
            "provider": "gcp",
            "project_id": project_id,
            "region": region,
            "bucket_name": outputs["bucket_name"],
            "service_account_email": outputs.get("service_account_email", ""),
            "repository_url": outputs["repository_url"],
        }

    def clean(self, state: dict) -> None:
        if state.get("runtime_image"):
            try:
                _run(["gcloud", "artifacts", "docker", "images", "delete",
                      state["runtime_image"], "--quiet",
                      "--project", state["project_id"]])
            except subprocess.CalledProcessError:
                pass
        var_args = [
            "-var", f"project_id={state['project_id']}",
            "-var", f"region={state['region']}",
            "-var", f"bucket_name={state['bucket_name']}",
        ]
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=TERRAFORM_DIR)

    def lithops_config(self, state: dict) -> dict:
        cfg: dict = {
            "lithops": {
                "backend": "gcp_functions",
                "storage": "gcp_storage",
                "log_level": "WARNING",
            },
            "gcp": {
                "project_name": state["project_id"],
                "region": state["region"],
            },
            "gcp_functions": {
                "runtime_memory": 256,
                "runtime_timeout": 540,
            },
            "gcp_storage": {
                "storage_bucket": state["bucket_name"],
            },
        }
        if state.get("runtime_image"):
            cfg["gcp_functions"]["runtime"] = state["runtime_image"]
        else:
            cfg["gcp_functions"]["extra_packages"] = ["google-cloud-storage"]
        return cfg

    def build_image(self, state: dict) -> str:
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        _run(["docker", "build", "--platform", "linux/amd64",
              "-t", image_url, str(DOCKER_DIR)])
        return image_url

    def push_image(self, state: dict) -> None:
        region = state["region"]
        _run(["gcloud", "auth", "configure-docker",
              f"{region}-docker.pkg.dev", "--quiet"])
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        _run(["docker", "push", image_url])


def _tf(args: list, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["terraform"] + args,
        cwd=cwd,
        check=True,
    )


def _run(args: list) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True)


def _tf_outputs(cwd: Path) -> dict:
    result = subprocess.run(
        ["terraform", "output", "-json"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    raw = json.loads(result.stdout)
    return {k: v["value"] for k, v in raw.items()}
