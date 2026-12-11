output "kms_key_arn" {
  description = "Primary KMS key ARN."
  value       = aws_kms_key.main.arn
}

output "kms_key_id" {
  description = "Primary KMS key id."
  value       = aws_kms_key.main.key_id
}

output "kms_alias_name" {
  description = "Primary KMS alias."
  value       = aws_kms_alias.main.name
}

output "pii_kms_key_arn" {
  description = "PII token map KMS key ARN."
  value       = aws_kms_key.pii.arn
}

output "pii_kms_alias_name" {
  description = "PII token map KMS alias."
  value       = aws_kms_alias.pii.name
}

output "models_kms_key_arn" {
  description = "Model signing key ARN in prod; null locally."
  value       = try(aws_kms_key.models[0].arn, null)
}

output "audit_bucket_name" {
  description = "WORM audit bucket name."
  value       = aws_s3_bucket.audit.id
}

output "audit_bucket_arn" {
  description = "WORM audit bucket ARN."
  value       = aws_s3_bucket.audit.arn
}

output "access_logs_bucket_name" {
  description = "S3 access log bucket name."
  value       = aws_s3_bucket.access_logs.id
}

output "access_logs_bucket_arn" {
  description = "S3 access log bucket ARN."
  value       = aws_s3_bucket.access_logs.arn
}

output "permission_boundary_arn" {
  description = "Permission boundary ARN for every role."
  value       = aws_iam_policy.boundary.arn
}

output "ecs_cluster_name" {
  description = "Shared ECS cluster name."
  value       = aws_ecs_cluster.main.name
}

output "ecs_cluster_arn" {
  description = "Shared ECS cluster ARN."
  value       = aws_ecs_cluster.main.arn
}

output "log_group_name" {
  description = "Shared application log group name."
  value       = aws_cloudwatch_log_group.main.name
}

output "log_group_arn" {
  description = "Shared application log group ARN."
  value       = aws_cloudwatch_log_group.main.arn
}

output "secret_arns" {
  description = "Secrets Manager container ARNs by short name."
  value       = { for name, secret in aws_secretsmanager_secret.this : name => secret.arn }
}

output "classifier_models_bucket_name" {
  description = "Versioned classifier model store bucket name."
  value       = aws_s3_bucket.classifier_models.id
}

output "classifier_models_bucket_arn" {
  description = "Versioned classifier model store bucket ARN."
  value       = aws_s3_bucket.classifier_models.arn
}
