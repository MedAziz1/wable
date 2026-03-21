"""Monkey patches for Lithops backends."""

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
