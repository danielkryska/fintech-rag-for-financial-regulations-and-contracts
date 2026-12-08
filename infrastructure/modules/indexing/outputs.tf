output "chunks_table_name" {
  description = "Chunk and embedding-cache table name."
  value       = aws_dynamodb_table.chunks.name
}

output "chunks_table_arn" {
  description = "Chunk and embedding-cache table ARN."
  value       = aws_dynamodb_table.chunks.arn
}

output "indexing_queue_name" {
  description = "Standard indexing queue name."
  value       = aws_sqs_queue.indexing.name
}

output "indexing_queue_url" {
  description = "Standard indexing queue URL."
  value       = aws_sqs_queue.indexing.id
}

output "indexing_queue_arn" {
  description = "Standard indexing queue ARN."
  value       = aws_sqs_queue.indexing.arn
}

output "embedding_queue_name" {
  description = "Embedding FIFO queue name."
  value       = aws_sqs_queue.embedding.name
}

output "embedding_queue_url" {
  description = "Embedding FIFO queue URL."
  value       = aws_sqs_queue.embedding.id
}

output "embedding_queue_arn" {
  description = "Embedding FIFO queue ARN."
  value       = aws_sqs_queue.embedding.arn
}

output "index_writer_queue_name" {
  description = "Index-writer FIFO queue name."
  value       = aws_sqs_queue.index_writer.name
}

output "index_writer_queue_url" {
  description = "Index-writer FIFO queue URL."
  value       = aws_sqs_queue.index_writer.id
}

output "index_writer_queue_arn" {
  description = "Index-writer FIFO queue ARN."
  value       = aws_sqs_queue.index_writer.arn
}

output "manifest_processed_rule_arn" {
  description = "EventBridge rule ARN matching FileProcessed manifests."
  value       = aws_cloudwatch_event_rule.manifest_processed.arn
}

output "coordinator_function_name" {
  description = "Indexing coordinator Lambda function name."
  value       = aws_lambda_function.coordinator.function_name
}

output "coordinator_function_arn" {
  description = "Indexing coordinator Lambda function ARN."
  value       = aws_lambda_function.coordinator.arn
}

output "embedding_function_name" {
  description = "Embedding worker Lambda function name."
  value       = aws_lambda_function.embedding.function_name
}

output "embedding_function_arn" {
  description = "Embedding worker Lambda function ARN."
  value       = aws_lambda_function.embedding.arn
}

output "index_writer_function_name" {
  description = "Index writer Lambda function name."
  value       = aws_lambda_function.index_writer.function_name
}

output "index_writer_function_arn" {
  description = "Index writer Lambda function ARN."
  value       = aws_lambda_function.index_writer.arn
}

output "coordinator_log_group_name" {
  description = "Indexing coordinator log group name."
  value       = aws_cloudwatch_log_group.coordinator.name
}

output "embedding_log_group_name" {
  description = "Embedding worker log group name."
  value       = aws_cloudwatch_log_group.embedding.name
}

output "index_writer_log_group_name" {
  description = "Index writer log group name."
  value       = aws_cloudwatch_log_group.index_writer.name
}

output "opensearch_security_group_id" {
  description = "OpenSearch security group id; the retrieve ingress is added in C5."
  value       = aws_security_group.opensearch.id
}

output "opensearch_url" {
  description = "OpenSearch URL used by the index writer: the compose container locally, the domain endpoint in prod."
  value       = local.opensearch_url
}

output "opensearch_domain_endpoint" {
  description = "Managed OpenSearch domain endpoint in prod; null locally."
  value       = try(aws_opensearch_domain.chunks[0].endpoint, null)
}
