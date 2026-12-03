locals {
  name_prefix = "rag"

  tags = {
    Project     = "rag"
    Environment = var.env
    ManagedBy   = "terraform"
  }

  network = data.terraform_remote_state.network.outputs
}

# Terraform owns the Lambda packaging. The handler zip is built straight from the
# source folder; the layer zip from the dependency directory staged by
# `make lambda-build` (`local/scripts/stage_lambda_deps.sh`), which only installs
# packages and never writes an archive.
data "archive_file" "lambda_code" {
  type        = "zip"
  source_dir  = "${path.root}/../../../backend/src"
  output_path = "${path.root}/../../../local/build/lambda/rag-backend.zip"
  excludes    = ["**/__pycache__/**", "**/*.pyc"]
}

data "archive_file" "lambda_deps" {
  type        = "zip"
  source_dir  = "${path.root}/../../../local/build/lambda/layer"
  output_path = "${path.root}/../../../local/build/lambda/rag-runtime-layer.zip"
  excludes    = ["**/__pycache__/**", "**/*.pyc"]
}

module "shared" {
  source    = "../../modules/shared"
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
  source    = "../../modules/web"
  providers = { aws = aws }

  env                = var.env
  name_prefix        = local.name_prefix
  kms_key_arn        = module.shared.kms_key_arn
  access_logs_bucket = module.shared.access_logs_bucket_name
  tags               = local.tags
}

# Step 5 defined the API route surface; step 9 wires the stores, the file-service
# Lambda, the rag-file-reg queue, and the step-6 REQUEST authorizer.
module "query" {
  source    = "../../modules/query"
  providers = { aws = aws }

  env                     = var.env
  name_prefix             = local.name_prefix
  kms_key_arn             = module.shared.kms_key_arn
  permission_boundary_arn = module.shared.permission_boundary_arn
  log_retention_days      = var.log_retention_days
  cors_allow_origin       = var.cors_allow_origin
  vpc_endpoint_ids        = compact([try(local.network.execute_api_endpoint_id, "")])
  tags                    = local.tags

  lambda_package_path          = data.archive_file.lambda_code.output_path
  lambda_layer_path            = data.archive_file.lambda_deps.output_path
  keycloak_admin               = var.keycloak_admin
  keycloak_admin_password      = var.keycloak_admin_password
  audit_bucket                 = module.shared.audit_bucket_name
  audit_bucket_arn             = module.shared.audit_bucket_arn
  access_logs_bucket           = module.shared.access_logs_bucket_name
  vpc_id                       = local.network.vpc_id
  endpoint_security_group_id   = local.network.endpoint_security_group_id
  lambda_subnet_ids            = local.network.app_subnet_ids
  s3_vpc_endpoint_id           = coalesce(local.network.s3_endpoint_id, "")
  enforce_vpce                 = var.enforce_vpce
  opensearch_url               = var.opensearch_url
  otel_endpoint                = var.otel_endpoint
  enable_file_reg_event_source = var.enable_file_reg_event_source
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

output "api_id" {
  description = "Files API Gateway REST API id."
  value       = module.query.api_id
}

output "api_invoke_url" {
  description = "Files API Gateway invoke URL for the local stage."
  value       = module.query.invoke_url
}

output "api_local_invoke_url" {
  description = "MiniStack execute-api base URL used by local clients and tests."
  value       = "${var.localstack_endpoint}/restapis/${module.query.api_id}/${module.query.stage_name}/_user_request_"
}

output "api_health_url" {
  description = "Unauthenticated health URL."
  value       = module.query.health_path
}

output "api_execution_arn" {
  description = "Files API execution ARN used by Lambda permissions."
  value       = module.query.execution_arn
}

output "api_access_log_group_name" {
  description = "CloudWatch log group receiving API Gateway JSON access logs."
  value       = module.query.access_log_group_name
}

output "api_cloudwatch_role_arn" {
  description = "Account-level API Gateway CloudWatch Logs role ARN."
  value       = module.query.cloudwatch_role_arn
}

output "api_authorizer_id" {
  description = "API Gateway REQUEST authorizer id."
  value       = module.query.authorizer_id
}

output "documents_table_name" {
  description = "DynamoDB documents table name."
  value       = module.query.documents_table_name
}

output "documents_table_arn" {
  description = "DynamoDB documents table ARN."
  value       = module.query.documents_table_arn
}

output "raw_docs_bucket_name" {
  description = "Private raw-document bucket name."
  value       = module.query.raw_docs_bucket_name
}

output "raw_docs_bucket_arn" {
  description = "Private raw-document bucket ARN."
  value       = module.query.raw_docs_bucket_arn
}

output "file_reg_queue_name" {
  description = "Registration SQS queue name."
  value       = module.query.file_reg_queue_name
}

output "file_reg_queue_url" {
  description = "Registration SQS queue URL."
  value       = module.query.file_reg_queue_url
}

output "file_reg_queue_arn" {
  description = "Registration SQS queue ARN."
  value       = module.query.file_reg_queue_arn
}

output "file_reg_dlq_name" {
  description = "Registration dead-letter queue name."
  value       = module.query.file_reg_dlq_name
}

output "file_reg_dlq_url" {
  description = "Registration dead-letter queue URL."
  value       = module.query.file_reg_dlq_url
}

output "file_reg_dlq_arn" {
  description = "Registration dead-letter queue ARN."
  value       = module.query.file_reg_dlq_arn
}

output "raw_docs_created_rule_arn" {
  description = "EventBridge rule ARN for S3 Object Created on raw/."
  value       = module.query.raw_docs_created_rule_arn
}

output "file_service_function_name" {
  description = "File service Lambda function name."
  value       = module.query.file_service_function_name
}

output "file_service_function_arn" {
  description = "File service Lambda function ARN."
  value       = module.query.file_service_function_arn
}

output "authorizer_function_name" {
  description = "Authorizer Lambda function name."
  value       = module.query.authorizer_function_name
}

output "authorizer_function_arn" {
  description = "Authorizer Lambda function ARN."
  value       = module.query.authorizer_function_arn
}

output "file_service_log_group_name" {
  description = "File service CloudWatch log group."
  value       = module.query.file_service_log_group_name
}

output "authorizer_log_group_name" {
  description = "Authorizer CloudWatch log group."
  value       = module.query.authorizer_log_group_name
}
