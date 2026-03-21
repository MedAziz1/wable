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
