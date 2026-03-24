output "bucket_name" {
  description = "S3 bucket name used for Lithops storage"
  value       = aws_s3_bucket.wable.bucket
}

output "region" {
  description = "AWS region"
  value       = var.region
}

output "execution_role_arn" {
  description = "IAM role ARN for Lambda execution"
  value       = aws_iam_role.wable_lambda.arn
}

output "access_key_id" {
  description = "AWS access key ID for Lithops"
  value       = aws_iam_access_key.wable.id
  sensitive   = true
}

output "secret_access_key" {
  description = "AWS secret access key for Lithops"
  value       = aws_iam_access_key.wable.secret
  sensitive   = true
}
