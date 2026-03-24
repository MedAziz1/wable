output "bucket_name" {
  description = "GCS bucket name used for Lithops storage"
  value       = google_storage_bucket.wable.name
}

output "service_account_email" {
  description = "Service account email for Wable runner"
  value       = google_service_account.wable.email
}

output "repository_url" {
  description = "Artifact Registry repository URL for container images"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/wable"
}
