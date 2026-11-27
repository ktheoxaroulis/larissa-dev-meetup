output "region" { value = var.region }
output "api_url" { value = aws_apigatewayv2_stage.default.invoke_url }
output "table_name" { value = aws_dynamodb_table.cafe.name }
output "artifacts_bucket" { value = aws_s3_bucket.artifacts.id }
output "image_param" { value = aws_ssm_parameter.table_image.name }
output "image_build_role_arn" { value = aws_iam_role.image_build.arn }
output "ai_secret_arn" { value = aws_secretsmanager_secret.ai_credential.arn }
output "orchestrator_function" { value = aws_lambda_function.orchestrator.function_name }
output "orchestrator_role" { value = aws_iam_role.orchestrator.name }
output "egress_connector_arn" { value = local.table_egress_connector }

output "screen_url" {
  value = "${trimsuffix(aws_apigatewayv2_stage.default.invoke_url, "/")}/screen"
}

# The key is in the #fragment: browsers never send it to the server or to logs.
output "bar_url" {
  value     = "${trimsuffix(aws_apigatewayv2_stage.default.invoke_url, "/")}/bar#key=${random_password.bar_key.result}"
  sensitive = true
}

output "admin_url" {
  value     = "${trimsuffix(aws_apigatewayv2_stage.default.invoke_url, "/")}/admin#key=${random_password.admin_key.result}"
  sensitive = true
}
