import json
import subprocess
from pathlib import Path
from string import Template
from google.cloud import run_v2
from google.cloud import artifactregistry_v1
from google.cloud import iam_admin_v1
from google.api_core import exceptions

from .base import Provider

TERRAFORM_DIR = Path(__file__).parent.parent.parent.parent / "terraform"
DOCKER_DIR = Path(__file__).parent.parent.parent.parent / "docker"
CONFIG_DIR = Path(__file__).parent.parent.parent.parent / "config"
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
        # Clean up Cloud Run services running our image
        try:
            client = run_v2.ServicesClient()
            parent = f"projects/{state['project_id']}/locations/{state['region']}"
            
            # List all services
            services = client.list_services(parent=parent)
            
            # Delete services running our image
            for service in services:
                # Check if service is running our wable-runtime image
                container_image = service.template.containers[0].image
                if IMAGE_NAME in container_image:
                    try:
                        client.delete_service(name=service.name)
                    except exceptions.NotFound:
                        # Service already deleted
                        pass
                    except Exception:
                        # Continue with other services if one fails
                        pass
        except Exception:
            # If SDK fails, continue with other cleanup
            pass

        # Clean up container image using SDK
        if state.get("runtime_image"):
            try:
                client = artifactregistry_v1.ArtifactRegistryClient()
                # Parse image path: us-central1-docker.pkg.dev/project/repo/image:tag
                image_parts = state["runtime_image"].split('/')
                region = image_parts[0].split('-')[0] + '-' + image_parts[0].split('-')[1]
                project = image_parts[1]
                repo = image_parts[2]
                image = image_parts[3]
                
                # Delete the image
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
        _tf(["destroy", "-auto-approve", "-input=false"] + var_args, cwd=TERRAFORM_DIR)

    def lithops_config(self, state: dict) -> dict:
        # Load base config from YAML file
        config_file = CONFIG_DIR / "lithops.yaml"
        
        if not config_file.exists():
            # Fallback to hardcoded config if file doesn't exist
            return self._default_lithops_config(state)
        
        import yaml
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
        
        cfg = yaml.safe_load(rendered)
        
        return cfg
    
    def _default_lithops_config(self, state: dict) -> dict:
        """Fallback hardcoded config"""
        cfg: dict = {
            "lithops": {
                "backend": "gcp_cloudrun",
                "storage": "gcp_storage",
                "log_level": "WARNING",
                "data_limit": False,
                "monitoring_interval": 2,
            },
            "gcp": {
                "project_name": state["project_id"],
                "region": state["region"],
                "credentials_path": state.get("credentials_path"),
            },
            "gcp_cloudrun": {
                "runtime_memory": 256,
                "runtime_timeout": 540,
                "max_workers": 800,
            },
            "gcp_storage": {
                "storage_bucket": state["bucket_name"],
            },
        }
        if state.get("runtime_image"):
            cfg["gcp_cloudrun"]["runtime"] = state["runtime_image"]
        else:
            cfg["gcp_cloudrun"]["extra_packages"] = ["google-cloud-storage"]
        return cfg

    def build_image(self, state: dict) -> str:
        from python_on_whales import docker
        
        image_url = f"{state['repository_url']}/{IMAGE_NAME}:{IMAGE_TAG}"
        # load=True is required when using platforms/buildx to load the image into the local docker daemon
        docker.build(str(DOCKER_DIR), tags=[image_url], platforms=["linux/amd64"], load=True)
        return image_url

    def push_image(self, state: dict) -> None:
        from python_on_whales import docker
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        
        # Get OAuth2 access token for Artifact Registry
        credentials = service_account.Credentials.from_service_account_file(
            state['credentials_path'],
            scopes=['https://www.googleapis.com/auth/cloud-platform']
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
