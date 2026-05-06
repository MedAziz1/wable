from abc import ABC, abstractmethod
from pathlib import Path


class Provider(ABC):
    @abstractmethod
    def init(self, project_id: str, region: str, bucket_name: str) -> dict:
        """Provision cloud resources. Returns state dict with at minimum:
        {'bucket_name': str, 'project_id': str, 'region': str}
        """

    @abstractmethod
    def clean(self, state: dict) -> None:
        """Destroy provisioned cloud resources."""

    @abstractmethod
    def lithops_config(self, state: dict) -> dict:
        """Return a Lithops-compatible config dict for this provider."""

    def apply_patches(self) -> None:
        """Apply Lithops backend patches for this provider. No-op by default."""
        pass

    def build_image(self, state: dict, docker_dir: "Path | None" = None) -> str:
        """Build the container runtime image. Returns the image URL.
        Override in providers that support container runtimes.
        """
        raise NotImplementedError(f"{type(self).__name__} does not support container runtimes.")

    def push_image(self, state: dict) -> None:
        """Push the container runtime image to the registry.
        Override in providers that support container runtimes.
        """
        raise NotImplementedError(f"{type(self).__name__} does not support container runtimes.")

    def clean_data(self, state: dict) -> None:
        """Clean all data from storage bucket. Called automatically after scans.
        Override in providers that support data cleanup.
        """
        pass

    def cleanup_jobs(self, lithops_config: dict) -> int:
        """Clean up Lithops worker jobs/deployments. Returns number of jobs cleaned.
        Override in providers that use Lithops for job execution.
        """
        return 0

    def check_runtime_exists(self, state: dict, config: dict) -> bool:
        """Check if runtime is deployed. Override for providers with custom deployment."""
        from wable.core.runtime import check_runtime_exists
        return check_runtime_exists(config)
