variable "region" {
  description = "AWS region for Lambda and S3"
  type        = string
  default     = "us-east-1"
}

variable "bucket_name" {
  description = "S3 bucket name for Lithops storage"
  type        = string
  default     = ""
}


