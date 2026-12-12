output "state_bucket_name" {
  description = "Terraform state bucket name."
  value       = module.state_bucket.bucket_name
}

output "state_bucket_arn" {
  description = "Terraform state bucket ARN."
  value       = module.state_bucket.bucket_arn
}

output "state_kms_key_arn" {
  description = "Terraform state bucket KMS key ARN."
  value       = module.state_bucket.kms_key_arn
}

output "vpc_id" {
  description = "VPC id."
  value       = module.vpc.vpc_id
}

output "vpc_cidr" {
  description = "VPC CIDR block."
  value       = module.vpc.vpc_cidr
}

output "availability_zones" {
  description = "Availability zones used."
  value       = module.vpc.availability_zones
}

output "app_subnet_ids" {
  description = "Application subnet ids."
  value       = module.vpc.app_subnet_ids
}

output "data_subnet_ids" {
  description = "Data subnet ids."
  value       = module.vpc.data_subnet_ids
}

output "endpoint_subnet_ids" {
  description = "Endpoint subnet ids."
  value       = module.vpc.endpoint_subnet_ids
}

output "private_subnet_ids" {
  description = "Application and data subnet ids."
  value       = module.vpc.private_subnet_ids
}

output "llm_egress_subnet_ids" {
  description = "Private LLM egress subnet ids; empty locally."
  value       = module.vpc.llm_egress_subnet_ids
}

output "route_table_ids" {
  description = "Route table ids, one per AZ."
  value       = module.vpc.route_table_ids
}

output "endpoint_security_group_id" {
  description = "Security group for interface endpoints."
  value       = module.vpc.endpoint_security_group_id
}

output "s3_endpoint_id" {
  description = "S3 gateway endpoint id, or null when disabled."
  value       = module.vpc.s3_endpoint_id
}

output "dynamodb_endpoint_id" {
  description = "DynamoDB gateway endpoint id, or null when disabled."
  value       = module.vpc.dynamodb_endpoint_id
}

output "execute_api_endpoint_id" {
  description = "execute-api interface endpoint id, or null when disabled."
  value       = module.vpc.execute_api_endpoint_id
}
