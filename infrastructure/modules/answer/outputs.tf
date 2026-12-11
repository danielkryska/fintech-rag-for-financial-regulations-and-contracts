output "answer_function_name" {
  description = "Answer worker Lambda function name."
  value       = aws_lambda_function.answer.function_name
}

output "answer_function_arn" {
  description = "Answer worker Lambda function ARN."
  value       = aws_lambda_function.answer.arn
}

output "answer_log_group_name" {
  description = "Answer worker CloudWatch log group name."
  value       = aws_cloudwatch_log_group.answer.name
}

output "pipeline_queue_urls" {
  description = "Pipeline FIFO queue URLs keyed by hop."
  value       = { for key, queue in aws_sqs_queue.pipeline : key => queue.id }
}

output "pipeline_queue_arns" {
  description = "Pipeline FIFO queue ARNs keyed by hop."
  value       = { for key, queue in aws_sqs_queue.pipeline : key => queue.arn }
}

output "pipeline_dlq_urls" {
  description = "Pipeline dead-letter queue URLs keyed by hop."
  value       = { for key, queue in aws_sqs_queue.dlq : key => queue.id }
}

output "edge_ecr_repository_url" {
  description = "Edge streaming image repository."
  value       = aws_ecr_repository.edge.repository_url
}

output "edge_ecs_service_name" {
  description = "Edge streaming ECS service name in prod; null locally."
  value       = try(aws_ecs_service.edge[0].name, null)
}

output "edge_alb_dns_name" {
  description = "Internal edge ALB DNS name in prod; null locally."
  value       = try(aws_lb.edge[0].dns_name, null)
}

output "edge_alb_arn" {
  description = "Internal edge ALB ARN in prod; null locally."
  value       = try(aws_lb.edge[0].arn, null)
}

output "edge_log_group_name" {
  description = "Edge streaming CloudWatch log group name."
  value       = aws_cloudwatch_log_group.edge.name
}

output "valkey_endpoint" {
  description = "Serverless Valkey endpoint address in prod; null locally."
  value       = try(aws_elasticache_serverless_cache.valkey[0].endpoint[0].address, null)
}
