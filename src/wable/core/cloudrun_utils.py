"""GCP-specific runner utilities for Wable."""

import hashlib

from google.cloud import run_v2


def check_service_exists_by_image(project_name: str, region: str, runtime_name: str) -> bool:
    """Check if a Cloud Run service exists whose container image matches runtime_name."""
    try:
        client = run_v2.ServicesClient()
        parent = f"projects/{project_name}/locations/{region}"
        for service in client.list_services(request={"parent": parent}):
            for container in service.template.containers:
                if runtime_name in container.image:
                    return True
    except Exception:
        pass
    return False


def find_service_by_image(project_name: str, region: str, runtime_name: str) -> str | None:
    """Find the actual Cloud Run service name that contains the given runtime image."""
    try:
        client = run_v2.ServicesClient()
        parent = f"projects/{project_name}/locations/{region}"

        for service in client.list_services(request={"parent": parent}):
            service_name = service.name.split('/')[-1]
            for container in service.template.containers:
                if runtime_name in container.image:
                    return service_name
    except Exception:
        pass
    return None


def cleanup_jobs_gcp(project_id: str, region: str, prefix: str = "lithops-worker-") -> int:
    """Delete Cloud Run services with a given name prefix."""
    try:
        client = run_v2.ServicesClient()
        parent = f"projects/{project_id}/locations/{region}"

        deleted_count = 0
        for service in client.list_services(request={"parent": parent}):
            service_name = service.name.split("/")[-1]
            if prefix in service_name:
                try:
                    client.delete_service(name=service.name)
                    deleted_count += 1
                except Exception as e:
                    print(f"Failed to delete service {service_name}: {e}")

        return deleted_count
    except Exception:
        return 0


from .patches import _patched_format_image_name


def _patched_format_service_name(self, runtime_name, runtime_memory, version):
    """Generate consistent service name for Lithops workers."""
    name = f'{runtime_name}-{runtime_memory}-{version}-{self.trigger}-{self.region}'
    name_hash = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    return f'lithops-worker-{version.replace(".", "")}-{name_hash}'


def patch_image_name_format():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun
        from lithops.version import __version__

        cloudrun.GCPCloudRunBackend._format_image_name = _patched_format_image_name

        def patched_service_name(self, runtime_name, runtime_memory, version=__version__):
            return _patched_format_service_name(self, runtime_name, runtime_memory, version)

        cloudrun.GCPCloudRunBackend._format_service_name = patched_service_name
    except ImportError:
        pass
