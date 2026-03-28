import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template

from rich.console import Console

from .base import Provider
from ..core.utils import get_package_dir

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
        creds_path.write_text(json.dumps({
            "access_key_id": outputs["access_key_id"],
            "secret_access_key": outputs["secret_access_key"],
        }))

        return {
            "provider": "aws",
            "region": outputs["region"],
            "bucket_name": outputs["bucket_name"],
            "execution_role_arn": outputs["execution_role_arn"],
            "access_key_id": outputs["access_key_id"],
            "secret_access_key": outputs["secret_access_key"],
            "credentials_path": str(creds_path),
        }

    def clean(self, state: dict) -> None:
        """Clean up AWS resources."""
        import boto3
        
        # Clean up S3 bucket data
        self._clean_bucket_data(state)
        
        # Clean up ECR repository
        if 'ecr_repository_name' in state:
            ecr = boto3.client('ecr', region_name=state['region'])
            try:
                # Delete all images in repository
                images = ecr.list_images(repositoryName=state['ecr_repository_name'])
                if images['imageIds']:
                    ecr.batch_delete_image(
                        repositoryName=state['ecr_repository_name'],
                        imageIds=images['imageIds']
                    )
                # Delete repository
                ecr.delete_repository(repositoryName=state['ecr_repository_name'], force=True)
            except ecr.exceptions.RepositoryNotFoundException:
                pass
            except Exception:
                pass

        var_args = [
            "-var", f"region={state['region']}",
            "-var", f"bucket_name={state['bucket_name']}",
        ]
        terraform_dir = get_package_dir("terraform/aws")
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

    def clean_data(self, state: dict) -> None:
        """Clean all data from S3 bucket."""
        self._clean_bucket_data(state)

    def cleanup_jobs(self, lithops_config: dict) -> int:
        """Clean up Lithops Lambda functions and clear runtime metadata cache."""
        from lithops import FunctionExecutor

        deleted_count = 0
        try:
            fexec = FunctionExecutor(config=lithops_config)
            # List and delete Lambda functions created by Lithops
            import boto3
            lambda_client = boto3.client('lambda', region_name=lithops_config['aws_lambda']['region'])
            
            prefix = "lithops-worker-"
            response = lambda_client.list_functions()
            for function in response.get('Functions', []):
                if function['FunctionName'].startswith(prefix):
                    try:
                        lambda_client.delete_function(FunctionName=function['FunctionName'])
                        deleted_count += 1
                    except Exception:
                        pass
        except Exception:
            pass

        # Clear cached metadata
        import os
        import shutil
        cache_dir = os.path.expanduser("~/.lithops/cache/lithops.runtimes")
        if os.path.exists(cache_dir):
            shutil.rmtree(cache_dir)

        return deleted_count

    def _clean_bucket_data(self, state: dict) -> None:
        """Clean all data from S3 bucket."""
        import boto3
        
        s3 = boto3.client('s3', region_name=state['region'])
        try:
            # Delete all objects
            objects = s3.list_objects_v2(Bucket=state['bucket_name'])
            if 'Contents' in objects:
                delete_keys = [{'Key': obj['Key']} for obj in objects['Contents']]
                s3.delete_objects(
                    Bucket=state['bucket_name'],
                    Delete={'Objects': delete_keys}
                )
        except Exception:
            pass

    def lithops_config(self, state: dict) -> dict:
        import yaml

        config_dir = get_package_dir("config")
        config_file = config_dir / "lithops-aws.yaml"

        if not config_file.exists():
            raise FileNotFoundError(
                f"Lithops config template not found at {config_file}. "
                "This should be packaged with the wable installation."
            )

        with open(config_file, 'r') as f:
            config_content = f.read()

        template = Template(config_content)

        rendered = template.safe_substitute({
            'ACCESS_KEY_ID': state.get('access_key_id', ''),
            'SECRET_ACCESS_KEY': state.get('secret_access_key', ''),
            'REGION': state['region'],
            'EXECUTION_ROLE_ARN': state.get('execution_role_arn', ''),
            'BUCKET_NAME': state['bucket_name'],
        })

        return yaml.safe_load(rendered)

    def build_image(self, state: dict, docker_dir: Path | None = None) -> str:
        from lithops import FunctionExecutor
        
        console = Console()
        lithops_cfg = self.lithops_config(state)

        if docker_dir is None:
            docker_dir = get_package_dir("docker")

        dockerfile = docker_dir / ("Dockerfile.aws" if docker_dir == get_package_dir("docker") else "Dockerfile")

        build_dir = tempfile.mkdtemp(prefix="wable-build-")
        original_cwd = os.getcwd()
        try:
            shutil.copy2(dockerfile, os.path.join(build_dir, dockerfile.name))
            os.chdir(build_dir)

            fexec = FunctionExecutor(config=lithops_cfg)
            
            # Check what attributes are available
            if hasattr(fexec.compute_handler, 'backend_handler'):
                backend = fexec.compute_handler.backend_handler
            else:
                # Try alternative attribute names
                backend = getattr(fexec.compute_handler, 'backend', None)
                if backend is None:
                    backend = getattr(fexec.compute_handler, 'compute_backend', None)
            
            console.print("[bold]Building runtime image...[/bold] This may take several minutes.")
            fexec.compute_handler.build_runtime(
                runtime_name=RUNTIME_NAME,
                file=str(os.path.join(build_dir, dockerfile.name)),
                extra_args=["--provenance=false"],
            )
            
            # Get the actual ECR repository name that Lithops created
            if backend and hasattr(backend, 'package'):
                state['ecr_repository_name'] = backend.package + "/wable"
            else:
                # Fallback: use runtime name directly
                state['ecr_repository_name'] = RUNTIME_NAME
        finally:
            os.chdir(original_cwd)
            shutil.rmtree(build_dir, ignore_errors=True)

        return RUNTIME_NAME

    def push_image(self, state: dict) -> None:
        pass


def _tf(args: list, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["terraform"] + args,
        cwd=cwd,
        check=True,
    )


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
