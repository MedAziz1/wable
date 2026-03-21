"""GCP-specific runner utilities for Wable."""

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
        from google.cloud import run_v2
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
                    pass
        
        return deleted_count
    except Exception:
        return 0


def patch_image_name_format():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun
        import hashlib
        from lithops.version import __version__

        def patched_format_image_name(self, runtime_name):
            """
            Format image name to support Artifact Registry (pkg.dev) format.
            Supports both GCR (gcr.io) and Artifact Registry (pkg.dev)
            """
            if 'pkg.dev' not in runtime_name:
                region_prefix = f"{self.region}-docker"
                result = f'{region_prefix}.pkg.dev/{self.project_name}/wable/{runtime_name}'
            else:
                result = runtime_name
            return result

        def patched_format_service_name(self, runtime_name, runtime_memory, version=__version__):
            name = f'{runtime_name}-{runtime_memory}-{version}-{self.trigger}-{self.region}'
            name_hash = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
            service_name = f'lithops-worker-{version.replace(".", "")}-{name_hash}'
            return service_name

        cloudrun.GCPCloudRunBackend._format_image_name = patched_format_image_name
        cloudrun.GCPCloudRunBackend._format_service_name = patched_format_service_name
    except ImportError:
        pass
