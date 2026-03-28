"""Monkey patches for Lithops backends."""


def _patched_format_image_name(self, runtime_name):
    """Format image name to support Artifact Registry (pkg.dev) format."""
    if 'pkg.dev' in runtime_name:
        return runtime_name
    region_prefix = f"{self.region}-docker"
    return f'{region_prefix}.pkg.dev/{self.project_name}/wable/{runtime_name}'


def patch_image_name_format():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun
        cloudrun.GCPCloudRunBackend._format_image_name = _patched_format_image_name
    except ImportError:
        pass
