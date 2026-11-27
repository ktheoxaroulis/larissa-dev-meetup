# Three functions from one package (built by scripts/package_lambdas.sh).
#   api          plain Lambda behind the HTTP API
#   orchestrator durable: one execution per order
#   service_host durable: one execution per evening

locals {
  common_env = { TABLE_NAME = aws_dynamodb_table.cafe.name }
  # fileexists: terraform destroy must work even when build/ is gone
  zip_hash = fileexists(var.lambda_zip) ? filebase64sha256(var.lambda_zip) : null
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.fn
  name              = "/aws/lambda/${each.value}"
  retention_in_days = 1 # logs are gone the day after the meetup
}

resource "aws_lambda_function" "orchestrator" {
  function_name    = local.fn.orchestrator
  role             = aws_iam_role.orchestrator.arn
  filename         = var.lambda_zip
  source_code_hash = local.zip_hash
  handler          = "orchestrator.handler"
  runtime          = "python3.13" # durable functions need 3.13+
  architectures    = ["arm64"]
  memory_size      = 256
  timeout          = 180
  publish          = true # durable functions are invoked through a version/alias

  durable_config {
    execution_timeout = 3600 # one order never lives longer than an hour
    retention_period  = 1    # days to keep the step history
  }

  environment {
    variables = merge(local.common_env, {
      TABLE_IMAGE_PARAM    = aws_ssm_parameter.table_image.name
      AI_SECRET_ARN        = aws_secretsmanager_secret.ai_credential.arn
      MODEL_ID             = var.model_id
      MAX_TOKENS           = tostring(var.max_tokens)
      VM_IDLE_SECONDS      = tostring(var.vm_idle_seconds)
      VM_SUSPENDED_SECONDS = tostring(var.vm_suspended_seconds)
      EGRESS_CONNECTOR_ARN = local.table_egress_connector
    })
  }

  timeouts {
    delete = "60m" # deleting a durable function can take a while
  }
  depends_on = [aws_cloudwatch_log_group.fn]
}

resource "aws_lambda_alias" "orchestrator_live" {
  name             = "live"
  function_name    = aws_lambda_function.orchestrator.function_name
  function_version = aws_lambda_function.orchestrator.version
}

resource "aws_lambda_function" "service_host" {
  function_name    = local.fn.service_host
  role             = aws_iam_role.service_host.arn
  filename         = var.lambda_zip
  source_code_hash = local.zip_hash
  handler          = "service_host.handler"
  runtime          = "python3.13"
  architectures    = ["arm64"]
  memory_size      = 128
  timeout          = 60
  publish          = true

  durable_config {
    execution_timeout = 10800 # the whole evening, up to 3 hours
    retention_period  = 1
  }

  environment {
    variables = merge(local.common_env, {
      WINDOW_MINUTES = tostring(var.window_minutes)
    })
  }

  timeouts {
    delete = "60m"
  }
  depends_on = [aws_cloudwatch_log_group.fn]
}

resource "aws_lambda_alias" "service_host_live" {
  name             = "live"
  function_name    = aws_lambda_function.service_host.function_name
  function_version = aws_lambda_function.service_host.version
}

resource "aws_lambda_function" "api" {
  function_name    = local.fn.api
  role             = aws_iam_role.api.arn
  filename         = var.lambda_zip
  source_code_hash = local.zip_hash
  handler          = "api.handler"
  runtime          = "python3.13"
  architectures    = ["arm64"]
  memory_size      = 256
  timeout          = 15

  environment {
    variables = merge(local.common_env, {
      ORCHESTRATOR_FN   = aws_lambda_alias.orchestrator_live.arn
      SERVICE_HOST_FN   = aws_lambda_alias.service_host_live.arn
      BAR_KEY           = random_password.bar_key.result
      ADMIN_KEY         = random_password.admin_key.result
      MAX_ACTIVE_ORDERS = tostring(var.max_active_orders)
      ORDERS_PER_SEAT   = tostring(var.orders_per_seat)
    })
  }
  depends_on = [aws_cloudwatch_log_group.fn]
}
