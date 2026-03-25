import json
import subprocess
from pathlib import Path
from string import Template
from google.cloud import run_v2
from google.cloud import artifactregistry_v1
from google.cloud import iam_admin_v1
from google.api_core import exceptions

from .base import Provider

IMAGE_NAME = "wable-runtime"
IMAGE_TAG = "latest"
OAUTH_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent


def _get_package_dir(subdir: str) -> Path:
    """Get path to package data directory."""
    return PROJECT_ROOT / subdir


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

        terraform_dir = _get_package_dir("terraform/gcp")
        _tf(["init", "-input=false"], cwd=terraform_dir)
        _tf(["apply", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

        outputs = _tf_outputs(terraform_dir)
        sa_email = outputs.get("service_account_email", "")
        
        # Generate JSON key for the service account using SDK
        from ..config import WABLE_DIR
        key_path = WABLE_DIR / "credentials.json"
        
        try:
            client = iam_admin_v1.IAMCredentialsClient()
            service_account_email = f"wable-runner@{project_id}.iam.gserviceaccount.com"
            
            # Create service account key
            response = client.generate_service_account_key(
                name=f"projects/{project_id}/serviceAccounts/{service_account_email}"
            )
            
            # Save key to file
            with open(key_path, 'w') as f:
                f.write(response.key_data)
                
        except Exception:
            # Fallback to gcloud CLI if SDK fails
            _run([
                "gcloud", "iam", "service-accounts", "keys", "create",
                str(key_path),
                "--iam-account", sa_email,
                "--project", project_id,
                "--quiet"
            ])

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
        try:
            client = run_v2.ServicesClient()
            parent = f"projects/{state['project_id']}/locations/{state['region']}"
            
            services = client.list_services(parent=parent)
            
            for service in services:
                container_image = service.template.containers[0].image
                if IMAGE_NAME in container_image:
                    try:
                        client.delete_service(name=service.name)
                    except exceptions.NotFound:
                        pass
                    except Exception:
                        pass
        except Exception:
            pass

        if state.get("runtime_image"):
            try:
                client = artifactregistry_v1.ArtifactRegistryClient()
                _, project, repo, image = state["runtime_image"].split('/')
                region = state["runtime_image"].split('-docker.pkg.dev')[0]
                image = image.split(':')[0]
                
                image_path = f"projects/{project}/locations/{region}/repositories/{repo}/packages/{image}"
                client.delete_package(name=image_path)
                
            except Exception:
                # Fallback to gcloud CLI if SDK fails
                _run(["gcloud", "artifacts", "docker", "images", "delete",
                      state["runtime_image"], "--quiet",
                      "--project", state["project_id"]])

        # Clean up Terraform resources
        var_args = [
            "-var", f"project_id={state['project_id']}",
            "-var", f"region={state['region']}",
            "-var", f"bucket_name={state['bucket_name']}",
        ]
        terraform_dir = _get_package_dir("terraform/gcp")
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=terraform_dir)

    def lithops_config(self, state: dict) -> dict:
        """Generate Lithops configuration from template."""
        import yaml
        
        config_dir = _get_package_dir("config")
        config_file = config_dir / "lithops-gcp.yaml"
        
        if not config_file.exists():
            raise FileNotFoundError(
                f"Lithops config template not found at {config_file}. "
                "This should be packaged with the wable installation."
            )
        
        with open(config_file, 'r') as f:
            config_content = f.read()
        
        # Substitute environment variables
        template = Template(config_content)
        
        rendered = template.safe_substitute({
            'PROJECT_ID': state['project_id'],
            'REGION': state['region'],
            'BUCKET_NAME': state['bucket_name'],
            'CREDENTIALS_PATH': state.get('credentials_path', ''),
            'RUNTIME_IMAGE': state.get('runtime_image', ''),
            'DOCKER_SERVER': f"{state['region']}-docker.pkg.dev",
        })
        
        return yaml.safe_load(rendered)

    def apply_patches(self) -> None:
        from wable.core.patches import patch_image_name_format
        patch_image_name_format()

    def build_image(self, state: dict, docker_dir: Path | None = None) -> str:
        from python_on_whales import docker
        
        if docker_dir is None:
            docker_dir = _get_package_dir("docker")
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        docker.build(
            str(docker_dir),
            file=str(docker_dir / "Dockerfile.gcp") if docker_dir == _get_package_dir("docker") else None,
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
            state['credentials_path'],
            scopes=[OAUTH_SCOPE]
        )
        auth_req = Request()
        credentials.refresh(auth_req)
        access_token = credentials.token
        
        registry = state['repository_url'].split('/')[0]
        
        docker.login(
            server=registry,
            username="oauth2accesstoken", 
            password=access_token
        )
        
        # Push image
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        docker.push(image_url)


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
