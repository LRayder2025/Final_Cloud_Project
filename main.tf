# 1. Providers and Variables
terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = "us-east-1"
}

variable "bucket_name" {
  type        = string
  description = "The name of your existing S3 bucket (defined in .tfvars)"
}

variable "steam_table_name" {
  type    = string
  default = "steam-tracking"
}

# 2. DynamoDB Table (Serverless Data Store)
resource "aws_dynamodb_table" "steam_table" {
  name         = var.steam_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "game_name"
  range_key    = "timestamp"

  attribute {
    name = "game_name"
    type = "S"
  }

  attribute {
    name = "timestamp"
    type = "S"
  }
}

# 3. IAM Role for AWS Lambda (Chalice Execution Role)
resource "aws_iam_role" "chalice_role" {
  name = "SteamChaliceLambdaRole"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      },
    ]
  })
}

# 4. IAM Policy referencing your .tfvars bucket name
resource "aws_iam_role_policy" "lambda_access_policy" {
  name = "SteamServerlessAccess"
  role = aws_iam_role.chalice_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # S3 Permissions referencing the variable
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObject", "s3:ListBucket"]
        Resource = [
          "arn:aws:s3:::${var.bucket_name}",
          "arn:aws:s3:::${var.bucket_name}/*"
        ]
      },
      {
        # DynamoDB Permissions for the tracked games table
        Effect   = "Allow"
        Action   = [
          "dynamodb:PutItem",
          "dynamodb:GetItem",
          "dynamodb:Query",
          "dynamodb:Scan",
          "dynamodb:DescribeTable"
        ]
        Resource = aws_dynamodb_table.steam_table.arn
      },
      {
        # CloudWatch Logging Permissions
        Effect   = "Allow"
        Action   = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "arn:aws:logs:*:*:*"
      }
    ]
  })
}

# 5. Outputs for Chalice Configuration
output "lambda_iam_role_arn" {
  description = "Set this as 'iam_role_arn' in your .chalice/config.json"
  value       = aws_iam_role.chalice_role.arn
}

output "target_s3_bucket" {
  description = "The bucket being used from your .tfvars"
  value       = var.bucket_name
}
