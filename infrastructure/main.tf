locals {
  name_prefix = "rag"

  tags = {
    Project     = "rag"
    Environment = var.env
    ManagedBy   = "terraform"
  }

  network = data.terraform_remote_state.network.outputs
}

module "shared" {
  source    = "./modules/shared"
  providers = { aws = aws }

  env                         = var.env
  name_prefix                 = local.name_prefix
  kms_deletion_window_in_days = var.kms_deletion_window_in_days
  log_retention_days          = var.log_retention_days
  access_log_retention_days   = var.access_log_retention_days
  worm_retention_days         = var.worm_retention_days
  enforce_vpce                = var.enforce_vpce
  s3_vpc_endpoint_id          = coalesce(local.network.s3_endpoint_id, "")
  secrets                     = var.secrets
  tags                        = local.tags
}

module "web" {
  source    = "./modules/web"
  providers = { aws = aws }

  env                = var.env
  name_prefix        = local.name_prefix
  kms_key_arn        = module.shared.kms_key_arn
  access_logs_bucket = module.shared.access_logs_bucket_name
  tags               = local.tags
}

output "network_vpc_id" {
  description = "VPC id from the network root remote state."
  value       = local.network.vpc_id
}

output "kms_key_arn" {
  description = "Shared KMS key ARN."
  value       = module.shared.kms_key_arn
}

output "audit_bucket_name" {
  description = "WORM audit bucket name."
  value       = module.shared.audit_bucket_name
}

output "access_logs_bucket_name" {
  description = "S3 access log bucket name."
  value       = module.shared.access_logs_bucket_name
}

output "permission_boundary_arn" {
  description = "Permission boundary ARN for roles."
  value       = module.shared.permission_boundary_arn
}

output "ecs_cluster_name" {
  description = "Shared ECS cluster name."
  value       = module.shared.ecs_cluster_name
}

output "web_assets_bucket_name" {
  description = "Web assets bucket name."
  value       = module.web.assets_bucket_name
}
