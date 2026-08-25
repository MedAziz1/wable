import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template

import yaml
from google.cloud import iam_admin_v1

from wable.config import WABLE_DIR
from wable.core.utils import get_package_dir, image_tag, terraform_workdir
from wable.providers.base import Provider

RUNTIME_BASE_NAME = "wable-runtime"


class GCPProvider(Provider):
    def init(self, project_id: str, region: str, bucket_name: str) -> dict:
        # Default region if not provided
        if not region:
            region = "us-central1"

        tf_vars = {
            "project_id": project_id,
        }
        tf_vars["region"] = region
        if bucket_name:
            tf_vars["bucket_name"] = bucket_name

        terraform_var_flags = []
        for var_name, var_value in tf_vars.items():
            terraform_var_flags += ["-var", f"{var_name}={var_value}"]

        terraform_dir = terraform_workdir("gcp")
        _tf(["init", "-input=false"], cwd=terraform_dir)
        _tf(
            ["apply", "-auto-approve", "-input=false"] + terraform_var_flags,
            cwd=terraform_dir,
        )

        outputs = _tf_outputs(terraform_dir)
        sa_email = outputs.get("service_account_email", "")

        # Generate JSON key for the service account using SDK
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

        # Clean up Lithops Cloud Run runtime if deployed
        try:
            from lithops import FunctionExecutor
            from lithops.version import __version__

            lithops_cfg = self.lithops_config(state)
            fexec = FunctionExecutor(config=lithops_cfg)
            runtime_name = lithops_cfg.get("gcp_cloudrun", {}).get("runtime")
            memory = lithops_cfg.get("gcp_cloudrun", {}).get("runtime_memory", 256)
            if runtime_name:
                try:
                    fexec.compute_handler.delete_runtime(
                        runtime_name, memory, __version__
                    )
                    logger.info(f"Deleted Cloud Run runtime: {runtime_name}")
                except Exception as e:
                    logger.warning(f"Failed to delete runtime {runtime_name}: {e}")
        except Exception as e:
            logger.warning(f"Failed to initialize Lithops for cleanup: {e}")

        self._clean_bucket_data(state)

        # Clean up container images
        if "runtime_image" in state:
            try:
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
            except Exception as e:
                logger.warning(f"Failed to delete container image: {e}")

        # Clean up Terraform resources
        terraform_var_flags = [
            "-var",
            f"project_id={state['project_id']}",
            "-var",
            f"region={state['region']}",
            "-var",
            f"bucket_name={state['bucket_name']}",
        ]
        terraform_dir = terraform_workdir("gcp")
        _tf(["init", "-input=false"], cwd=terraform_dir)
        _tf(
            ["destroy", "-auto-approve", "-input=false"] + terraform_var_flags,
            cwd=terraform_dir,
        )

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
                "DOCKER_SERVER": f"{state['region']}-docker.pkg.dev",
            }
        )

        base_config = yaml.safe_load(rendered)

        # Point Lithops at the built (content-tagged) image once it exists
        if state.get("runtime_image"):
            base_config["gcp_cloudrun"]["runtime"] = state["runtime_image"]

        return base_config

    @staticmethod
    def _deep_update(base: dict, overrides: dict) -> None:
        for key, value in overrides.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                base[key].update(value)
            else:
                base[key] = value

    def build_image(self, state: dict, docker_dir: Path | None = None) -> str:
        from lithops import FunctionExecutor

        lithops_cfg = self.lithops_config(state)

        if docker_dir is None:
            docker_dir = get_package_dir("docker")

        dockerfile = docker_dir / (
            "Dockerfile.gcp"
            if docker_dir == get_package_dir("docker")
            else "Dockerfile"
        )

        build_dir = tempfile.mkdtemp(prefix="wable-build-")
        original_cwd = os.getcwd()
        try:
            shutil.copy2(dockerfile, os.path.join(build_dir, dockerfile.name))
            shutil.copy2(
                docker_dir / "lithops_cloudrun.zip",
                os.path.join(build_dir, "lithops_cloudrun.zip"),
            )
            shutil.copy2(docker_dir / "tools.sh", os.path.join(build_dir, "tools.sh"))

            tag = image_tag(
                os.path.join(build_dir, dockerfile.name),
                os.path.join(build_dir, "lithops_cloudrun.zip"),
                os.path.join(build_dir, "tools.sh"),
            )
            runtime_name = f"{RUNTIME_BASE_NAME}:{tag}"

            os.chdir(build_dir)

            fexec = FunctionExecutor(config=lithops_cfg)

            fexec.compute_handler.build_runtime(
                runtime_name=runtime_name,
                file=str(os.path.join(build_dir, dockerfile.name)),
                extra_args=["--provenance=false"],
            )
        finally:
            os.chdir(original_cwd)
            shutil.rmtree(build_dir, ignore_errors=True)

        return runtime_name

    def check_runtime_exists(self, state: dict, config: dict) -> bool:
        """Check if Lithops runtime metadata exists for the configured image."""
        try:
            from lithops import FunctionExecutor
            from lithops.version import __version__

            fexec = FunctionExecutor(config=config)
            backend_config = config.get("gcp_cloudrun", {})
            runtime_name = backend_config.get("runtime")
            memory = backend_config.get("runtime_memory", 256)
            if not runtime_name:
                return False

            runtime_key = fexec.compute_handler.get_runtime_key(
                runtime_name, memory, __version__
            )
            runtime_meta = fexec.internal_storage.get_runtime_meta(runtime_key)
            return runtime_meta is not None
        except Exception:
            return False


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
