# One role per function, each with only what it needs.
# The table MicroVMs get NO role at all: there are no AWS keys inside them.

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

locals {
  fn_arn = { for k, v in local.fn : k => "arn:aws:lambda:${var.region}:${local.account_id}:function:${v}" }
  microvm_resources = [
    "arn:aws:lambda:${var.region}:${local.account_id}:microvm:*",
    "arn:aws:lambda:${var.region}:${local.account_id}:microvm-image:*",
    "arn:aws:lambda:${var.region}:aws:network-connector:*",
    "arn:aws:lambda:${var.region}:${local.account_id}:network-connector:*",
  ]
}

# ── Order Orchestrator: AI + MicroVM + database ──────────────────────────────
resource "aws_iam_role" "orchestrator" {
  name               = "${local.name}-orchestrator"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "orchestrator_durable" {
  role       = aws_iam_role.orchestrator.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicDurableExecutionRolePolicy"
}

data "aws_iam_policy_document" "orchestrator" {
  statement {
    sid       = "Database"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.cafe.arn]
  }
  statement {
    sid = "TableMicroVMs"
    actions = ["lambda:RunMicrovm", "lambda:GetMicrovm", "lambda:ResumeMicrovm",
    "lambda:TerminateMicrovm", "lambda:CreateMicrovmAuthToken"]
    resources = local.microvm_resources
  }
  statement {
    # RunMicrovm attaches network connectors (HTTP_INGRESS, and the no-internet
    # VPC egress connector): AWS checks this separately, like iam:PassRole.
    sid     = "TableMicroVMNetwork"
    actions = ["lambda:PassNetworkConnector"]
    resources = [
      "arn:aws:lambda:${var.region}:aws:network-connector:*",
      "arn:aws:lambda:${var.region}:${local.account_id}:network-connector:*",
    ]
  }
  statement {
    sid       = "ImagePointer"
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.table_image.arn]
  }
  statement {
    sid       = "ClaudeCredential"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.ai_credential.arn]
  }
  statement {
    sid       = "DurableCheckpoints"
    actions   = ["lambda:CheckpointDurableExecution", "lambda:GetDurableExecutionState"]
    resources = ["${local.fn_arn.orchestrator}:*"]
  }
}

resource "aws_iam_role_policy" "orchestrator" {
  role   = aws_iam_role.orchestrator.id
  policy = data.aws_iam_policy_document.orchestrator.json
}

# ── Service Host: opens and closes ordering windows ──────────────────────────
resource "aws_iam_role" "service_host" {
  name               = "${local.name}-service-host"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "service_host_durable" {
  role       = aws_iam_role.service_host.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicDurableExecutionRolePolicy"
}

data "aws_iam_policy_document" "service_host" {
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.cafe.arn]
  }
  statement {
    actions   = ["lambda:CheckpointDurableExecution", "lambda:GetDurableExecutionState"]
    resources = ["${local.fn_arn.service_host}:*"]
  }
}

resource "aws_iam_role_policy" "service_host" {
  role   = aws_iam_role.service_host.id
  policy = data.aws_iam_policy_document.service_host.json
}

# ── API: pages, orders, callbacks ────────────────────────────────────────────
resource "aws_iam_role" "api" {
  name               = "${local.name}-api"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "api_logs" {
  role       = aws_iam_role.api.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "api" {
  statement {
    sid = "Database"
    actions = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem",
    "dynamodb:DeleteItem", "dynamodb:Scan"]
    resources = [aws_dynamodb_table.cafe.arn]
  }
  statement {
    sid = "StartAndWakeDurable"
    actions = ["lambda:InvokeFunction", "lambda:SendDurableExecutionCallbackSuccess",
    "lambda:SendDurableExecutionCallbackFailure"]
    resources = ["${local.fn_arn.orchestrator}:*", "${local.fn_arn.service_host}:*"]
  }
  statement {
    sid       = "ScreenAndKillVms"
    actions   = ["lambda:GetMicrovm", "lambda:TerminateMicrovm"]
    resources = local.microvm_resources
  }
}

resource "aws_iam_role_policy" "api" {
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

# ── Image build role: Lambda assumes it while building the table image ───────
# (AWS docs, "Create your first Lambda MicroVM": read the zip from S3, write build logs)
data "aws_iam_policy_document" "image_build_trust" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "image_build" {
  name               = "${local.name}-image-build"
  assume_role_policy = data.aws_iam_policy_document.image_build_trust.json
}

data "aws_iam_policy_document" "image_build" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/*"]
  }
  statement {
    actions   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${local.account_id}:*"]
  }
}

resource "aws_iam_role_policy" "image_build" {
  role   = aws_iam_role.image_build.id
  policy = data.aws_iam_policy_document.image_build.json
}
