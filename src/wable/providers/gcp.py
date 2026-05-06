import json
import subprocess
from pathlib import Path
from string import Template
from google.cloud import run_v2
from google.cloud import iam_admin_v1
from google.api_core import exceptions

from .base import Provider
from ..core.utils import get_package_dir

IMAGE_NAME = "wable-runtime"
IMAGE_TAG = "latest"
OAUTH_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


class GCPProvider(Provider):
    def init(self, project_id: str, region: str, bucket_name: str) -> dict:
        tf_vars = {
            "project_id": project_id,
        }
        if region:
            tf_vars["region"] = region
        if bucket_name:
            tf_vars["bucket_name"] = bucket_name

        var_args = []
        for k, v in tf_vars.items():
            var_args += ["-var", f"{k}={v}"]

        terraform_dir = get_package_dir("terraform/gcp")
        _tf(["init", "-input=false"], cwd=terraform_dir)
        _tf(["apply", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

        outputs = _tf_outputs(terraform_dir)
        sa_email = outputs.get("service_account_email", "")

        # Generate JSON key for the service account using SDK
        from ..config import WABLE_DIR

        key_path = WABLE_DIR / "gcp_credentials.json"

        try:
            client = iam_admin_v1.IAMCredentialsClient()

            # Create service account key
            response = client.generate_service_account_key(
                name=f"projects/{project_id}/serviceAccounts/{sa_email}"
            )

            # Save key to file
            with open(key_path, "w") as f:
                f.write(response.key_data)

        except Exception:
            # Fallback to gcloud CLI if SDK fails
            _run(
                [
                    "gcloud",
                    "iam",
                    "service-accounts",
                    "keys",
                    "create",
                    str(key_path),
                    "--iam-account",
                    sa_email,
                    "--project",
                    project_id,
                    "--quiet",
                ]
            )

        return {
            "provider": "gcp",
            "project_id": project_id,
            "region": region,
            "bucket_name": outputs["bucket_name"],
            "service_account_email": sa_email,
            "repository_url": outputs["repository_url"],
            "credentials_path": str(key_path),
        }

    def clean(self, state: dict) -> None:
        import logging

        logger = logging.getLogger(__name__)

        try:
            client = run_v2.ServicesClient()
            parent = f"projects/{state['project_id']}/locations/{state['region']}"

            services = client.list_services(parent=parent)

            for service in services:
                container_image = service.template.containers[0].image
                if IMAGE_NAME in container_image:
                    try:
                        client.delete_service(name=service.name)
                        logger.info(f"Deleted Cloud Run service: {service.name}")
                    except exceptions.NotFound:
                        logger.warning(f"Service already gone: {service.name}")
                    except Exception as e:
                        logger.error(f"Failed to delete service {service.name}: {e}")
        except Exception as e:
            logger.warning(f"Failed to list Cloud Run services: {e}")

        self._clean_bucket_data(state)

        # Clean up container images
        if "runtime_image" in state:
            _run(
                [
                    "gcloud",
                    "artifacts",
                    "docker",
                    "images",
                    "delete",
                    state["runtime_image"],
                    "--quiet",
                    "--project",
                    state["project_id"],
                ]
            )

        # Clean up Terraform resources
        var_args = [
            "-var",
            f"project_id={state['project_id']}",
            "-var",
            f"region={state['region']}",
            "-var",
            f"bucket_name={state['bucket_name']}",
        ]
        terraform_dir = get_package_dir("terraform/gcp")
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

    def clean_data(self, state: dict) -> None:
        """Clean all data from GCS bucket."""
        self._clean_bucket_data(state)

    def cleanup_jobs(self, lithops_config: dict) -> int:
        """Clean up Lithops Cloud Run services and clear runtime metadata."""
        import logging

        logger = logging.getLogger(__name__)
        import os
        import shutil

        errors = []
        deleted_count = 0

        try:
            from lithops import FunctionExecutor
            from lithops.version import __version__

            fexec = FunctionExecutor(config=lithops_config)
            runtime_name = lithops_config.get("gcp_cloudrun", {}).get("runtime")
            memory = lithops_config.get("gcp_cloudrun", {}).get("runtime_memory", 256)
            if runtime_name:
                try:
                    fexec.compute_handler.delete_runtime(
                        runtime_name, memory, __version__
                    )
                    deleted_count += 1
                    logger.info(f"Deleted Cloud Run runtime: {runtime_name}")
                except Exception as e:
                    errors.append(
                        f"Failed to delete Cloud Run runtime {runtime_name}: {e}"
                    )
                runtime_key = fexec.compute_handler.get_runtime_key(
                    runtime_name, memory, __version__
                )
                try:
                    fexec.internal_storage.delete_runtime_meta(runtime_key)
                except Exception as e:
                    errors.append(f"Failed to delete runtime metadata: {e}")
        except Exception as e:
            errors.append(f"Failed to initialize Lithops FunctionExecutor: {e}")

        cache_dir = os.path.expanduser("~/.lithops/cache")
        if os.path.exists(cache_dir):
            shutil.rmtree(cache_dir)

        if errors:
            raise RuntimeError(
                f"Cleanup completed with {len(errors)} error(s): {'; '.join(errors)}"
            )

        return deleted_count

    def _clean_bucket_data(self, state: dict) -> None:
        """Clean all data from GCS bucket."""
        import logging

        logger = logging.getLogger(__name__)
        from google.cloud import storage

        try:
            client = storage.Client(project=state["project_id"])
            bucket = client.bucket(state["bucket_name"])

            blobs = list(bucket.list_blobs())
            for blob in blobs:
                blob.delete()
            logger.info(
                f"Deleted {len(blobs)} blobs from bucket {state['bucket_name']}"
            )
        except Exception as e:
            logger.error(f"Failed to clean bucket {state['bucket_name']}: {e}")

    def lithops_config(self, state: dict) -> dict:
        """Generate Lithops configuration from template."""
        import yaml
        from wable.config import read_lithops_config

        config_dir = get_package_dir("config")
        config_file = config_dir / "lithops-gcp.yaml"

        if not config_file.exists():
            raise FileNotFoundError(
                f"Lithops config template not found at {config_file}. "
                "This should be packaged with the wable installation."
            )

        with open(config_file, "r") as f:
            config_content = f.read()

        template = Template(config_content)

        rendered = template.safe_substitute(
            {
                "PROJECT_ID": state["project_id"],
                "REGION": state["region"],
                "BUCKET_NAME": state["bucket_name"],
                "CREDENTIALS_PATH": state.get("credentials_path", ""),
                "RUNTIME_IMAGE": state.get("runtime_image", ""),
                "DOCKER_SERVER": f"{state['region']}-docker.pkg.dev",
            }
        )

        base_config = yaml.safe_load(rendered)

        user_config = read_lithops_config()
        if user_config:
            self._deep_update(base_config, user_config)

        return base_config

    @staticmethod
    def _deep_update(base: dict, overrides: dict) -> None:
        for key, value in overrides.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                base[key].update(value)
            else:
                base[key] = value

    def apply_patches(self) -> None:
        from wable.core.patches import patch_image_name_format

        patch_image_name_format()

    def build_image(self, state: dict, docker_dir: Path | None = None) -> str:
        from python_on_whales import docker

        if docker_dir is None:
            docker_dir = get_package_dir("docker")
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        dockerfile = docker_dir / (
            "Dockerfile.gcp"
            if docker_dir == get_package_dir("docker")
            else "Dockerfile"
        )
        docker.build(
            str(docker_dir),
            file=str(dockerfile),
            tags=[image_url],
            platforms=["linux/amd64"],
            load=True,
        )
        return image_url

    def push_image(self, state: dict) -> None:
        from python_on_whales import docker
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        credentials = service_account.Credentials.from_service_account_file(
            state["credentials_path"], scopes=[OAUTH_SCOPE]
        )
        auth_req = Request()
        credentials.refresh(auth_req)
        access_token = credentials.token

        registry = state["repository_url"].split("/")[0]

        docker.login(
            server=registry, username="oauth2accesstoken", password=access_token
        )

        # Push image
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        docker.push(image_url)

    def check_runtime_exists(self, state: dict, config: dict) -> bool:
        """Check if Cloud Run service exists using our runtime image."""
        from wable.core.cloudrun_utils import check_service_exists_by_image

        return check_service_exists_by_image(
            state["project_id"],
            state["region"],
            IMAGE_NAME
        )


def _tf(args: list, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["terraform"] + args,
        cwd=cwd,
        check=True,
    )


def _run(args: list, capture_output: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, capture_output=capture_output, text=True)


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
