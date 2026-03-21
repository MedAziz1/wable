"""Deployment status enumeration for Wable runtime deployments."""

from enum import Enum


class DeployStatus(Enum):
    """Status of runtime deployment operations."""
    DEPLOYED = "deployed"
    ALREADY_EXISTS = "already_exists"
    FAILED = "failed"


class DeploymentTracker:
    """Tracks deployment status and metadata."""
    
    def __init__(self):
        self._status = DeployStatus.FAILED
        self.service_name: str | None = None
    
    def set_status(self, status: DeployStatus):
        """Set the deployment status."""
        self._status = status
    
    def get_status(self) -> DeployStatus:
        """Get the deployment status."""
        return self._status
    
    def get_service_name(self) -> str | None:
        """Get the actual service name that was deployed/used."""
        return self.service_name
