output "temp_meta_table_name" {
  description = "Processing-record table name."
  value       = aws_dynamodb_table.temp_meta.name
}

output "temp_meta_table_arn" {
  description = "Processing-record table ARN."
  value       = aws_dynamodb_table.temp_meta.arn
}

output "raw_docs_created_rule_arn" {
  description = "EventBridge rule ARN for S3 Object Created on raw/."
  value       = aws_cloudwatch_event_rule.raw_docs_created.arn
}

output "temp_chunks_bucket_name" {
  description = "Temporary chunk bucket name."
  value       = aws_s3_bucket.temp_chunks.id
}

output "temp_chunks_bucket_arn" {
  description = "Temporary chunk bucket ARN."
  value       = aws_s3_bucket.temp_chunks.arn
}

output "processed_bucket_name" {
  description = "Processed document bucket name."
  value       = aws_s3_bucket.processed.id
}

output "processed_bucket_arn" {
  description = "Processed document bucket ARN."
  value       = aws_s3_bucket.processed.arn
}

output "quarantine_bucket_name" {
  description = "Quarantine bucket name."
  value       = aws_s3_bucket.quarantine.id
}

output "quarantine_bucket_arn" {
  description = "Quarantine bucket ARN."
  value       = aws_s3_bucket.quarantine.arn
}

output "orchestrator_queue_name" {
  description = "Orchestrator FIFO queue name."
  value       = aws_sqs_queue.workflow["orchestrator"].name
}

output "orchestrator_queue_url" {
  description = "Orchestrator FIFO queue URL."
  value       = aws_sqs_queue.workflow["orchestrator"].id
}

output "orchestrator_queue_arn" {
  description = "Orchestrator FIFO queue ARN."
  value       = aws_sqs_queue.workflow["orchestrator"].arn
}

output "pdf_queue_url" {
  description = "PDF worker FIFO queue URL."
  value       = aws_sqs_queue.workflow["pdf"].id
}

output "pdf_queue_arn" {
  description = "PDF worker FIFO queue ARN."
  value       = aws_sqs_queue.workflow["pdf"].arn
}

output "pii_queue_url" {
  description = "PII worker FIFO queue URL."
  value       = aws_sqs_queue.workflow["pii"].id
}

output "pii_queue_arn" {
  description = "PII worker FIFO queue ARN."
  value       = aws_sqs_queue.workflow["pii"].arn
}

output "temp_reg_queue_url" {
  description = "Promotion worker FIFO queue URL."
  value       = aws_sqs_queue.workflow["temp_reg"].id
}

output "temp_reg_queue_arn" {
  description = "Promotion worker FIFO queue ARN."
  value       = aws_sqs_queue.workflow["temp_reg"].arn
}

output "orchestrator_function_name" {
  description = "Orchestrator Lambda function name."
  value       = aws_lambda_function.orchestrator.function_name
}

output "orchestrator_function_arn" {
  description = "Orchestrator Lambda function ARN."
  value       = aws_lambda_function.orchestrator.arn
}

output "pdf_function_name" {
  description = "PDF worker Lambda function name."
  value       = aws_lambda_function.pdf.function_name
}

output "pdf_function_arn" {
  description = "PDF worker Lambda function ARN."
  value       = aws_lambda_function.pdf.arn
}

output "pii_function_name" {
  description = "PII worker Lambda function name."
  value       = aws_lambda_function.pii.function_name
}

output "pii_function_arn" {
  description = "PII worker Lambda function ARN."
  value       = aws_lambda_function.pii.arn
}

output "temp_reg_function_name" {
  description = "Promotion worker Lambda function name."
  value       = aws_lambda_function.temp_reg.function_name
}

output "temp_reg_function_arn" {
  description = "Promotion worker Lambda function ARN."
  value       = aws_lambda_function.temp_reg.arn
}

output "orchestrator_log_group_name" {
  description = "Orchestrator CloudWatch log group name."
  value       = aws_cloudwatch_log_group.orchestrator.name
}

output "pdf_log_group_name" {
  description = "PDF worker CloudWatch log group name."
  value       = aws_cloudwatch_log_group.pdf.name
}

output "pii_log_group_name" {
  description = "PII worker CloudWatch log group name."
  value       = aws_cloudwatch_log_group.pii.name
}

output "temp_reg_log_group_name" {
  description = "Promotion worker CloudWatch log group name."
  value       = aws_cloudwatch_log_group.temp_reg.name
}

output "worker_security_group_id" {
  description = "Ingestion worker security group id."
  value       = aws_security_group.worker.id
}
