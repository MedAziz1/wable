import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template
from wable.config import read_lithops_config

from rich.console import Console

from wable.core.utils import get_package_dir
from wable.providers.base import Provider

RUNTIME_NAME = "wable:latest"


class AWSProvider(Provider):
    def init(self, project_id: str, region: str, bucket_name: str) -> dict:
        tf_vars = {}
        if region:
            tf_vars["region"] = region
        if bucket_name:
            tf_vars["bucket_name"] = bucket_name

        var_args = []
        for k, v in tf_vars.items():
            var_args += ["-var", f"{k}={v}"]

        terraform_dir = get_package_dir("terraform/aws")
        _tf(["init", "-input=false"], cwd=terraform_dir)
        _tf(["apply", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

        outputs = _tf_outputs(terraform_dir)

        from ..config import WABLE_DIR

        creds_path = WABLE_DIR / "aws_credentials.json"
        WABLE_DIR.mkdir(parents=True, exist_ok=True)
        creds_path.write_text(
            json.dumps(
                {
                    "access_key_id": outputs["access_key_id"],
                    "secret_access_key": outputs["secret_access_key"],
                }
            )
        )

        return {
            "provider": "aws",
            "region": outputs["region"],
            "bucket_name": outputs["bucket_name"],
            "execution_role_arn": outputs["execution_role_arn"],
            "credentials_path": str(creds_path),
        }

    def clean(self, state: dict) -> None:
        """Clean up AWS resources."""
        import boto3

        # Clean up S3 bucket data
        self._clean_bucket_data(state)

        # Clean up ECR repository
        if "ecr_repository_name" in state:
            ecr = boto3.client("ecr", region_name=state["region"])
            try:
                # Delete all images in repository
                images = ecr.list_images(repositoryName=state["ecr_repository_name"])
                if images["imageIds"]:
                    ecr.batch_delete_image(
                        repositoryName=state["ecr_repository_name"],
                        imageIds=images["imageIds"],
                    )
                # Delete repository
                ecr.delete_repository(
                    repositoryName=state["ecr_repository_name"], force=True
                )
            except ecr.exceptions.RepositoryNotFoundException:
                pass
            except Exception:
                pass

        var_args = [
            "-var",
            f"region={state['region']}",
            "-var",
            f"bucket_name={state['bucket_name']}",
        ]
        terraform_dir = get_package_dir("terraform/aws")
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

    def clean_data(self, state: dict) -> None:
        """Clean all data from S3 bucket."""
        self._clean_bucket_data(state)

    def cleanup_jobs(self, lithops_config: dict) -> int:
        """Clean up Lithops Lambda functions and clear runtime metadata."""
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
            runtime_name = lithops_config.get("aws_lambda", {}).get("runtime")
            memory = lithops_config.get("aws_lambda", {}).get("runtime_memory", 512)
            if runtime_name:
                try:
                    fexec.compute_handler.delete_runtime(
                        runtime_name, memory, __version__
                    )
                    deleted_count += 1
                    logger.info(f"Deleted Lambda runtime: {runtime_name}")
                except Exception as e:
                    errors.append(
                        f"Failed to delete Lambda runtime {runtime_name}: {e}"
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
        """Clean all data from S3 bucket."""
        import logging

        logger = logging.getLogger(__name__)
        import boto3

        s3 = boto3.client("s3", region_name=state["region"])
        try:
            objects = s3.list_objects_v2(Bucket=state["bucket_name"])
            if "Contents" in objects:
                delete_keys = [{"Key": obj["Key"]} for obj in objects["Contents"]]
                s3.delete_objects(
                    Bucket=state["bucket_name"], Delete={"Objects": delete_keys}
                )
                logger.info(
                    f"Deleted {len(delete_keys)} objects from bucket {state['bucket_name']}"
                )
        except Exception as e:
            logger.error(f"Failed to clean bucket {state['bucket_name']}: {e}")

    def _apply_ecr_lifecycle_policy(self, state: dict) -> None:
        """Apply lifecycle policy to ECR repository if not already present."""
        import boto3

        ecr = boto3.client("ecr", region_name=state["region"])
        repo_name = state.get("ecr_repository_name", "wable")

        try:
            # Check if repository exists
            ecr.describe_repositories(repositoryNames=[repo_name])
        except ecr.exceptions.RepositoryNotFoundException:
            return
        except Exception:
            return

        try:
            # Get current lifecycle policy
            ecr.get_lifecycle_policy(repositoryName=repo_name)
            return
        except ecr.exceptions.LifecyclePolicyNotFoundException:
            pass
        except Exception:
            return

        try:
            lifecycle_policy = {
                "rules": [
                    {
                        "rulePriority": 1,
                        "description": "Keep last 2 images to minimize storage costs",
                        "selection": {
                            "tagStatus": "any",
                            "countType": "imageCountMoreThan",
                            "countNumber": 2,
                        },
                        "action": {"type": "expire"},
                    }
                ]
            }
            ecr.put_lifecycle_policy(
                repositoryName=repo_name,
                lifecyclePolicyText=json.dumps(lifecycle_policy),
            )
        except Exception:
            pass

    def lithops_config(self, state: dict) -> dict:
        import yaml
        from ..config import WABLE_DIR

        config_dir = get_package_dir("config")
        config_file = config_dir / "lithops-aws.yaml"

        if not config_file.exists():
            raise FileNotFoundError(
                f"Lithops config template not found at {config_file}. "
                "This should be packaged with the wable installation."
            )

        creds_path = WABLE_DIR / "aws_credentials.json"
        creds = json.loads(creds_path.read_text())

        with open(config_file, "r") as f:
            config_content = f.read()

        template = Template(config_content)

        rendered = template.safe_substitute(
            {
                "ACCESS_KEY_ID": creds["access_key_id"],
                "SECRET_ACCESS_KEY": creds["secret_access_key"],
                "REGION": state["region"],
                "EXECUTION_ROLE_ARN": state.get("execution_role_arn", ""),
                "BUCKET_NAME": state["bucket_name"],
            }
        )

        base_config = yaml.safe_load(rendered)

        user_config = read_lithops_config("aws")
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

    def build_image(self, state: dict, docker_dir: Path | None = None) -> str:
        from lithops import FunctionExecutor

        console = Console()
        lithops_cfg = self.lithops_config(state)

        if docker_dir is None:
            docker_dir = get_package_dir("docker")

        dockerfile = docker_dir / (
            "Dockerfile.aws"
            if docker_dir == get_package_dir("docker")
            else "Dockerfile"
        )

        build_dir = tempfile.mkdtemp(prefix="wable-build-")
        original_cwd = os.getcwd()
        try:
            shutil.copy2(dockerfile, os.path.join(build_dir, dockerfile.name))
            shutil.copy2(
                docker_dir / "lithops_lambda.zip",
                os.path.join(build_dir, "lithops_lambda.zip"),
            )
            shutil.copy2(docker_dir / "tools.sh", os.path.join(build_dir, "tools.sh"))
            os.chdir(build_dir)

            fexec = FunctionExecutor(config=lithops_cfg)

            # Check what attributes are available
            if hasattr(fexec.compute_handler, "backend_handler"):
                backend = fexec.compute_handler.backend_handler
            else:
                # Try alternative attribute names
                backend = getattr(fexec.compute_handler, "backend", None)
                if backend is None:
                    backend = getattr(fexec.compute_handler, "compute_backend", None)

            console.print(
                "[bold]Building runtime image...[/bold] This may take several minutes."
            )
            fexec.compute_handler.build_runtime(
                runtime_name=RUNTIME_NAME,
                file=str(os.path.join(build_dir, dockerfile.name)),
                extra_args=["--provenance=false"],
            )

            # Get the actual ECR repository name that Lithops created
            if backend and hasattr(backend, "package"):
                state["ecr_repository_name"] = backend.package + "/wable"
            else:
                # Fallback: use runtime name directly
                state["ecr_repository_name"] = RUNTIME_NAME

            # Apply lifecycle policy to ECR repository if not present
            self._apply_ecr_lifecycle_policy(state)
        finally:
            os.chdir(original_cwd)
            shutil.rmtree(build_dir, ignore_errors=True)

        return RUNTIME_NAME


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
