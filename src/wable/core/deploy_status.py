"""Deployment status enumeration for Wable runtime deployments."""

from enum import Enum


class DeployStatus(Enum):
    """Status of runtime deployment operations."""
    DEPLOYED = "deployed"
    ALREADY_EXISTS = "already_exists"
    FAILED = "failed"


