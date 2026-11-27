# Data and configuration: the database, the image pointer, the API key secret,
# the S3 bucket for image builds, and the keys for the barista and admin pages.

data "aws_caller_identity" "me" {}

locals {
  name       = var.project
  account_id = data.aws_caller_identity.me.account_id
  fn = {
    api          = "${var.project}-api"
    orchestrator = "${var.project}-orchestrator"
    service_host = "${var.project}-service-host"
  }
}

resource "random_id" "suffix" {
  byte_length = 3
}

# S3 bucket the image build uploads its zip to. force_destroy: ./down.sh empties it.
resource "aws_s3_bucket" "artifacts" {
  bucket        = "${local.name}-artifacts-${local.account_id}-${random_id.suffix.hex}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# One table holds everything: service state, tables, orders, counters.
resource "aws_dynamodb_table" "cafe" {
  name         = local.name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}

# The MicroVM image is built by scripts/build_image.sh (there is no Terraform
# resource for MicroVM images yet). The script writes the image ARN here and the
# orchestrator reads it. Terraform creates the parameter and never overwrites it.
resource "aws_ssm_parameter" "table_image" {
  name  = "/${local.name}/table-image-arn"
  type  = "String"
  value = "none"

  lifecycle {
    ignore_changes = [value]
  }
}

# The Claude credential: the Anthropic API key. Terraform creates an EMPTY
# secret; ./up.sh puts the value with the AWS CLI, so it never lands in Terraform
# state. ./down.sh deletes it at once (no recovery window) and checks it is gone.
resource "aws_secretsmanager_secret" "ai_credential" {
  name                    = "${local.name}/ai-credential"
  recovery_window_in_days = 0
}

# Keys for the /bar and /admin pages. ./up.sh prints links that carry them.
resource "random_password" "bar_key" {
  length  = 20
  special = false
}

resource "random_password" "admin_key" {
  length  = 24
  special = false
}
