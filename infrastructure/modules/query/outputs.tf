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

output "authorizer_id" {
  description = "API Gateway REQUEST authorizer id."
  value       = aws_api_gateway_authorizer.this.id
}

output "documents_table_name" {
  description = "DynamoDB documents table name."
  value       = aws_dynamodb_table.documents.name
}

output "documents_table_arn" {
  description = "DynamoDB documents table ARN."
  value       = aws_dynamodb_table.documents.arn
}

output "raw_docs_bucket_name" {
  description = "Private raw-document bucket name."
  value       = aws_s3_bucket.raw_docs.id
}

output "raw_docs_bucket_arn" {
  description = "Private raw-document bucket ARN."
  value       = aws_s3_bucket.raw_docs.arn
}

output "file_reg_queue_name" {
  description = "Registration SQS queue name."
  value       = aws_sqs_queue.file_reg.name
}

output "file_reg_queue_url" {
  description = "Registration SQS queue URL."
  value       = aws_sqs_queue.file_reg.id
}

output "file_reg_queue_arn" {
  description = "Registration SQS queue ARN."
  value       = aws_sqs_queue.file_reg.arn
}

output "file_reg_dlq_name" {
  description = "Registration dead-letter queue name."
  value       = aws_sqs_queue.file_reg_dlq.name
}

output "file_reg_dlq_url" {
  description = "Registration dead-letter queue URL."
  value       = aws_sqs_queue.file_reg_dlq.id
}

output "file_reg_dlq_arn" {
  description = "Registration dead-letter queue ARN."
  value       = aws_sqs_queue.file_reg_dlq.arn
}

output "file_service_function_name" {
  description = "File service Lambda function name."
  value       = aws_lambda_function.file_service.function_name
}

output "file_service_function_arn" {
  description = "File service Lambda function ARN."
  value       = aws_lambda_function.file_service.arn
}

output "authorizer_function_name" {
  description = "Authorizer Lambda function name."
  value       = aws_lambda_function.authorizer.function_name
}

output "authorizer_function_arn" {
  description = "Authorizer Lambda function ARN."
  value       = aws_lambda_function.authorizer.arn
}

output "file_service_log_group_name" {
  description = "File service CloudWatch log group."
  value       = aws_cloudwatch_log_group.file_service.name
}

output "authorizer_log_group_name" {
  description = "Authorizer CloudWatch log group."
  value       = aws_cloudwatch_log_group.authorizer.name
}

output "questions_table_name" {
  description = "Question-record table name."
  value       = aws_dynamodb_table.questions.name
}

output "questions_table_arn" {
  description = "Question-record table ARN."
  value       = aws_dynamodb_table.questions.arn
}

output "quota_table_name" {
  description = "Quota table name."
  value       = aws_dynamodb_table.quota.name
}

output "quota_table_arn" {
  description = "Quota table ARN."
  value       = aws_dynamodb_table.quota.arn
}

output "feedback_table_name" {
  description = "Feedback table name."
  value       = aws_dynamodb_table.feedback.name
}

output "feedback_table_arn" {
  description = "Feedback table ARN."
  value       = aws_dynamodb_table.feedback.arn
}

output "bff_function_name" {
  description = "Query BFF Lambda function name."
  value       = aws_lambda_function.bff.function_name
}

output "bff_function_arn" {
  description = "Query BFF Lambda function ARN."
  value       = aws_lambda_function.bff.arn
}

output "bff_log_group_name" {
  description = "Query BFF CloudWatch log group."
  value       = aws_cloudwatch_log_group.bff.name
}

output "pii_hydration_function_name" {
  description = "PII hydration Lambda function name."
  value       = aws_lambda_function.pii_hydration.function_name
}

output "pii_hydration_function_arn" {
  description = "PII hydration Lambda function ARN."
  value       = aws_lambda_function.pii_hydration.arn
}

output "query_prep_function_name" {
  description = "Query preparation Lambda function name."
  value       = aws_lambda_function.query_prep.function_name
}

output "query_prep_function_arn" {
  description = "Query preparation Lambda function ARN."
  value       = aws_lambda_function.query_prep.arn
}

output "retrieve_function_name" {
  description = "Retrieval Lambda function name."
  value       = aws_lambda_function.retrieve.function_name
}

output "retrieve_function_arn" {
  description = "Retrieval Lambda function ARN."
  value       = aws_lambda_function.retrieve.arn
}

output "context_builder_function_name" {
  description = "Context builder Lambda function name."
  value       = aws_lambda_function.context_builder.function_name
}

output "context_builder_function_arn" {
  description = "Context builder Lambda function ARN."
  value       = aws_lambda_function.context_builder.arn
}

output "retrieve_role_arn" {
  description = "Retrieval worker role ARN for the OpenSearch access policy."
  value       = aws_iam_role.retrieve.arn
}

output "retrieve_security_group_id" {
  description = "Retrieval worker security group id for the OpenSearch egress and ingress."
  value       = aws_security_group.retrieve.id
}

output "glossary_table_name" {
  description = "Versioned static glossary table name."
  value       = aws_dynamodb_table.glossary.name
}

output "glossary_table_arn" {
  description = "Versioned static glossary table ARN."
  value       = aws_dynamodb_table.glossary.arn
}

output "glossary_seed_role_arn" {
  description = "Role that may write glossary items."
  value       = aws_iam_role.glossary_seed.arn
}
