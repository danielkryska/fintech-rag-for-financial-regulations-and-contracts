output "bucket_name" {
  description = "Terraform state bucket name."
  value       = aws_s3_bucket.state.id
}

output "bucket_arn" {
  description = "Terraform state bucket ARN."
  value       = aws_s3_bucket.state.arn
}

output "kms_key_arn" {
  description = "State bucket KMS key ARN."
  value       = aws_kms_key.state.arn
}

output "kms_alias" {
  description = "State bucket KMS alias."
  value       = aws_kms_alias.state.name
}
