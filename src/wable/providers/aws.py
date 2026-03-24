import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template

from .base import Provider

RUNTIME_NAME = "wable:latest"
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent


def _get_package_dir(subdir: str) -> Path:
    return PROJECT_ROOT / subdir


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

        terraform_dir = _get_package_dir("terraform/aws")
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
        lithops_cfg = self.lithops_config(state)
        try:
            from lithops import FunctionExecutor
            fexec = FunctionExecutor(config=lithops_cfg)
            fexec.compute_handler.clean()
        except Exception:
            pass

        # Delete ECR repository created by Lithops
        if 'ecr_repository_name' in state:
            try:
                import boto3
                ecr = boto3.client(
                    'ecr',
                    region_name=state['region'],
                    aws_access_key_id=state['access_key_id'],
                    aws_secret_access_key=state['secret_access_key']
                )
                try:
                    ecr.delete_repository(repositoryName=state['ecr_repository_name'], force=True)
                except ecr.exceptions.RepositoryNotFoundException:
                    pass
            except Exception:
                pass

        var_args = [
            "-var", f"region={state['region']}",
            "-var", f"bucket_name={state['bucket_name']}",
        ]
        terraform_dir = _get_package_dir("terraform/aws")
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

    def lithops_config(self, state: dict) -> dict:
        import yaml

        config_dir = _get_package_dir("config")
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

        lithops_cfg = self.lithops_config(state)

        if docker_dir is None:
            docker_dir = _get_package_dir("docker")

        if docker_dir == _get_package_dir("docker"):
            dockerfile = docker_dir / "Dockerfile.aws"
        else:
            dockerfile = docker_dir / "Dockerfile"

        build_dir = tempfile.mkdtemp(prefix="wable-build-")
        original_cwd = os.getcwd()
        try:
            shutil.copy2(dockerfile, os.path.join(build_dir, dockerfile.name))
            os.chdir(build_dir)

            fexec = FunctionExecutor(config=lithops_cfg)
            fexec.compute_handler.build_runtime(
                runtime_name=RUNTIME_NAME,
                file=str(os.path.join(build_dir, dockerfile.name)),
                extra_args=["--provenance=false"],
            )
            
            # Get the actual ECR repository name that Lithops created
            backend = fexec.compute_handler.backend_handler
            state['ecr_repository_name'] = backend.package + "/wable"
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
