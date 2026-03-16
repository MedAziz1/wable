variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Functions and GCS bucket"
  type        = string
  default     = "us-central1"
}

variable "bucket_name" {
  description = "GCS bucket name for Lithops storage (must be globally unique)"
  type        = string
  default     = ""
}
