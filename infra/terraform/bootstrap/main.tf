# Run once per AWS account: a spending alarm, and the bucket that stores the cluster's Terraform state.
# This folder's own state stays on the laptop (gitignored): the bucket can't store the state that creates it.
terraform {
  required_version = ">= 1.15"
  required_providers {
    aws = { source = "hashicorp/aws", version = "6.75.0" }
  }
}

provider "aws" {
  region = "ap-south-1"
}

variable "alert_email" {
  description = "Where the budget alert goes. Set it in terraform.tfvars (gitignored), the repo is public."
  type        = string
}

data "aws_caller_identity" "me" {}

resource "aws_budgets_budget" "usage" {
  name         = "self-heal-usage"
  budget_type  = "COST"
  limit_amount = "5"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Count usage BEFORE credits. Otherwise the budget reads $0 until the credits are gone.
  cost_types {
    include_credit = false
    include_refund = false
  }

  dynamic "notification" {
    for_each = [20, 100] # percent of $5: at $1 and at $5
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}

resource "aws_s3_bucket" "state" {
  bucket        = "self-heal-tfstate-${data.aws_caller_identity.me.account_id}"
  force_destroy = true # lets `terraform destroy` here clean up at the end of the project
}

# Keeps older copies of the state, so a corrupted one can be recovered.
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
