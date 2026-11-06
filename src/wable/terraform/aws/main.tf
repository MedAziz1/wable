terraform {
  required_version = ">= 1.3"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile != "" ? var.aws_profile : null
}

resource "random_id" "suffix" {
  byte_length = 4
}

locals {
  bucket_name = var.bucket_name != "" ? var.bucket_name : "wable-${random_id.suffix.hex}"

  # Inline policies only: some operators hold iam:CreateRole/CreateUser but are
  # denied iam:CreatePolicy (managed policies are commonly locked down because
  # editing a shared policy can affect other principals). Inline policies need
  # only PutRolePolicy/PutUserPolicy and disappear with their principal on
  # destroy, so there is also no account-global policy name to collide with.
  runtime_policy_doc = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "s3:*",
          "lambda:*",
          "ecr:*",
          "iam:PassRole",
          "sts:GetCallerIdentity",
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_s3_bucket" "wable" {
  bucket        = local.bucket_name
  force_destroy = true
}

resource "aws_s3_bucket_lifecycle_configuration" "wable" {
  bucket = aws_s3_bucket.wable.id

  rule {
    id     = "cleanup"
    status = "Enabled"
    filter {}

    expiration {
      days = 1
    }
  }
}


resource "aws_iam_role" "wable_lambda" {
  name = "wable-lambda-execution"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy" "wable_lambda" {
  name   = "wable-runtime"
  role   = aws_iam_role.wable_lambda.name
  policy = local.runtime_policy_doc
}

resource "aws_iam_user" "wable" {
  name = "wable-runner"
}

resource "aws_iam_user_policy" "wable" {
  name   = "wable-runtime"
  user   = aws_iam_user.wable.name
  policy = local.runtime_policy_doc
}

resource "aws_iam_access_key" "wable" {
  user = aws_iam_user.wable.name
}


