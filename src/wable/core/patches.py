"""Monkey patches for Lithops backends."""

def patch_image_name_format():
    """Monkey patch to add Artifact Registry support to Lithops GCP Cloud Run backend."""
    try:
        from lithops.serverless.backends.gcp_cloudrun import cloudrun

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

        cloudrun.GCPCloudRunBackend._format_image_name = patched_format_image_name
    except ImportError:
        pass
