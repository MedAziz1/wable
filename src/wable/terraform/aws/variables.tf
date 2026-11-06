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

variable "aws_profile" {
  description = "AWS shared credentials profile to use (empty = default credential chain)"
  type        = string
  default     = ""
}


