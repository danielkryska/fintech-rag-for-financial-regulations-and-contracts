output "api_id" {
  description = "REST API id."
  value       = aws_api_gateway_rest_api.this.id
}

output "api_name" {
  description = "REST API name."
  value       = aws_api_gateway_rest_api.this.name
}

output "api_arn" {
  description = "REST API ARN."
  value       = aws_api_gateway_rest_api.this.arn
}

output "execution_arn" {
  description = "Execution ARN used by Lambda permissions (steps 6/9)."
  value       = aws_api_gateway_rest_api.this.execution_arn
}

output "stage_name" {
  description = "Deployed stage name (the environment name)."
  value       = aws_api_gateway_stage.this.stage_name
}

output "invoke_url" {
  description = "Base invoke URL for the stage."
  value       = aws_api_gateway_stage.this.invoke_url
}

output "health_path" {
  description = "Unauthenticated health route."
  value       = "${aws_api_gateway_stage.this.invoke_url}/health"
}

output "access_log_group_name" {
  description = "CloudWatch log group receiving JSON access logs."
  value       = aws_cloudwatch_log_group.access.name
}

output "cloudwatch_role_arn" {
  description = "Account-level API Gateway CloudWatch Logs role ARN."
  value       = aws_iam_role.apigw_cloudwatch.arn
}
