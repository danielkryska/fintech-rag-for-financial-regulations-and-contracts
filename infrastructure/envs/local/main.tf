locals {
  name_prefix = "rag"

  tags = {
    Project     = "rag"
    Environment = var.env
    ManagedBy   = "terraform"
  }

  network = data.terraform_remote_state.network.outputs

  # Passed as names rather than module outputs so query can consume ingestion
  # outputs without creating a module cycle.
  raw_docs_bucket_name = "${local.name_prefix}-raw-docs-${var.env}"
  documents_table_name = "${local.name_prefix}-documents-${var.env}"
  file_reg_queue_name  = "${local.name_prefix}-file-reg-${var.env}"

  chunks_table_name    = "${local.name_prefix}-chunks-${var.env}"
  questions_table_name = "${local.name_prefix}-questions-${var.env}"
  quota_table_name     = "${local.name_prefix}-quota-${var.env}"
  feedback_table_name  = "${local.name_prefix}-feedback-${var.env}"
  glossary_table_name  = "${local.name_prefix}-glossary-${var.env}"

  pipeline_queues = {
    pii_hydration = {
      name       = "${local.name_prefix}-pii-hydration-${var.env}.fifo"
      visibility = 360
    }
    query_prep = {
      name       = "${local.name_prefix}-query-prep-${var.env}.fifo"
      visibility = 180
    }
    retrieve = {
      name       = "${local.name_prefix}-retrieve-${var.env}.fifo"
      visibility = 360
    }
    context_builder = {
      name       = "${local.name_prefix}-context-builder-${var.env}.fifo"
      visibility = 360
    }
    answer = {
      name       = "${local.name_prefix}-answer-${var.env}.fifo"
      visibility = 1800
    }
  }

  # The query module needs the queue URLs while the answer module needs query's
  # table and function outputs. Building the URLs from the names keeps the two
  # modules from referencing each other.
  sqs_url_base = var.use_localstack ? "${var.localstack_endpoint}/${data.aws_caller_identity.current.account_id}" : "https://sqs.${var.region}.amazonaws.com/${data.aws_caller_identity.current.account_id}"
  pipeline_queue_urls = {
    for key, queue in local.pipeline_queues : key => "${local.sqs_url_base}/${queue.name}"
  }
  pipeline_queue_arns = {
    for key, queue in local.pipeline_queues : key => "arn:${data.aws_partition.current.partition}:sqs:${var.region}:${data.aws_caller_identity.current.account_id}:${queue.name}"
  }

  valkey_url = var.valkey_password == "" ? (
    "redis://${var.valkey_host}:6379/0"
    ) : (
    "redis://:${var.valkey_password}@${var.valkey_host}:6379/0"
  )
}

data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}

moved {
  from = module.query.aws_cloudwatch_event_rule.raw_docs_created
  to   = module.ingestion.aws_cloudwatch_event_rule.raw_docs_created
}

moved {
  from = module.query.aws_cloudwatch_event_target.raw_docs_created
  to   = module.ingestion.aws_cloudwatch_event_target.raw_docs_created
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

module "ingestion" {
  source    = "../../modules/ingestion"
  providers = { aws = aws }

  env                        = var.env
  name_prefix                = local.name_prefix
  aws_region                 = var.region
  kms_key_arn                = module.shared.kms_key_arn
  pii_kms_key_arn            = module.shared.pii_kms_key_arn
  pii_key_alias              = module.shared.pii_kms_alias_name
  permission_boundary_arn    = module.shared.permission_boundary_arn
  log_retention_days         = var.log_retention_days
  vpc_id                     = local.network.vpc_id
  endpoint_security_group_id = local.network.endpoint_security_group_id
  lambda_subnet_ids          = local.network.app_subnet_ids
  ecs_cluster_arn            = module.shared.ecs_cluster_arn
  ecs_subnet_ids             = local.network.app_subnet_ids
  emulator                   = var.use_localstack
  ner_url                    = var.ner_url
  ner_timeout_seconds        = var.ner_timeout_seconds
  ner_model_image_uri        = var.ner_model_image_uri
  ner_instance_type          = var.ner_instance_type
  pii_worker_image_tag       = var.pii_worker_image_tag
  s3_vpc_endpoint_id         = coalesce(local.network.s3_endpoint_id, "")
  enforce_vpce               = var.enforce_vpce
  tags                       = local.tags
  lambda_package_path        = data.archive_file.lambda_code.output_path
  lambda_layer_path          = data.archive_file.lambda_deps.output_path
  aws_endpoint_url           = var.localstack_endpoint
  otel_endpoint              = var.otel_endpoint
  raw_docs_bucket            = local.raw_docs_bucket_name
  file_reg_queue_name        = local.file_reg_queue_name
  documents_table            = local.documents_table_name
  audit_bucket               = module.shared.audit_bucket_name
  audit_bucket_arn           = module.shared.audit_bucket_arn
  access_logs_bucket         = module.shared.access_logs_bucket_name
  worm_retention_days        = var.worm_retention_days
  temp_meta_ttl_days         = 7
}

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
  ingest_client_secret         = var.ingest_client_secret
  audit_bucket                 = module.shared.audit_bucket_name
  audit_bucket_arn             = module.shared.audit_bucket_arn
  access_logs_bucket           = module.shared.access_logs_bucket_name
  processed_bucket             = module.ingestion.processed_bucket_name
  processed_bucket_arn         = module.ingestion.processed_bucket_arn
  vpc_id                       = local.network.vpc_id
  endpoint_security_group_id   = local.network.endpoint_security_group_id
  lambda_subnet_ids            = local.network.app_subnet_ids
  s3_vpc_endpoint_id           = coalesce(local.network.s3_endpoint_id, "")
  enforce_vpce                 = var.enforce_vpce
  opensearch_url               = var.opensearch_url
  otel_endpoint                = var.otel_endpoint
  enable_file_reg_event_source = var.enable_file_reg_event_source
  temp_meta_table_name         = module.ingestion.temp_meta_table_name
  temp_meta_table_arn          = module.ingestion.temp_meta_table_arn
  temp_meta_ttl_days           = 7
  orchestrator_queue_url       = module.ingestion.orchestrator_queue_url
  orchestrator_queue_arn       = module.ingestion.orchestrator_queue_arn
  pdf_queue_url                = module.ingestion.pdf_queue_url
  pdf_queue_arn                = module.ingestion.pdf_queue_arn
  pii_queue_url                = module.ingestion.pii_queue_url
  pii_queue_arn                = module.ingestion.pii_queue_arn
  temp_reg_queue_url           = module.ingestion.temp_reg_queue_url
  temp_reg_queue_arn           = module.ingestion.temp_reg_queue_arn
  raw_docs_created_rule_arn    = module.ingestion.raw_docs_created_rule_arn

  chunks_table_name    = local.chunks_table_name
  questions_table_name = local.questions_table_name
  quota_table_name     = local.quota_table_name
  feedback_table_name  = local.feedback_table_name
  glossary_table_name  = local.glossary_table_name
  pii_map_table_name   = module.ingestion.pii_map_table_name
  pii_map_table_arn    = module.ingestion.pii_map_table_arn
  pii_key_alias        = module.shared.pii_kms_alias_name
  pii_kms_key_arn      = module.shared.pii_kms_key_arn
  secret_arns          = module.shared.secret_arns

  pii_hydration_queue_url   = local.pipeline_queue_urls["pii_hydration"]
  pii_hydration_queue_arn   = local.pipeline_queue_arns["pii_hydration"]
  query_prep_queue_url      = local.pipeline_queue_urls["query_prep"]
  query_prep_queue_arn      = local.pipeline_queue_arns["query_prep"]
  retrieve_queue_url        = local.pipeline_queue_urls["retrieve"]
  retrieve_queue_arn        = local.pipeline_queue_arns["retrieve"]
  context_builder_queue_url = local.pipeline_queue_urls["context_builder"]
  context_builder_queue_arn = local.pipeline_queue_arns["context_builder"]
  answer_queue_url          = local.pipeline_queue_urls["answer"]
  answer_queue_arn          = local.pipeline_queue_arns["answer"]

  bff_client_secret             = var.bff_client_secret
  pii_hydration_client_secret   = var.pii_hydration_client_secret
  query_prep_client_secret      = var.query_prep_client_secret
  retrieve_client_secret        = var.retrieve_client_secret
  context_builder_client_secret = var.context_builder_client_secret

  ner_url             = var.ner_url
  ner_timeout_seconds = var.ner_timeout_seconds

  embedding_model              = var.embedding_model
  embedding_base_url           = var.embedding_base_url
  embedding_api_key            = var.embedding_api_key
  embedding_timeout_seconds    = var.embedding_timeout_seconds
  embedding_cost_per_1k_tokens = var.embedding_cost_per_1k_tokens

  classifier_model_bucket     = module.shared.classifier_models_bucket_name
  classifier_model_bucket_arn = module.shared.classifier_models_bucket_arn
  classifier_model_prefix     = var.classifier_model_prefix

  llm_mode              = var.llm_mode
  llm_base_url          = var.llm_base_url
  llm_api_key           = var.llm_api_key
  llm_model             = var.llm_model
  llm_egress_subnet_ids = try(local.network.llm_egress_subnet_ids, [])
  llm_egress_cidrs      = var.llm_egress_cidrs

  rerank_url               = var.rerank_url
  rerank_timeout_ms        = var.rerank_timeout_ms
  rerank_bedrock_model_arn = var.rerank_bedrock_model_arn

  opensearch_knn_ef_search    = var.opensearch_knn_ef_search
  opensearch_query_timeout_ms = var.opensearch_query_timeout_ms
}

module "indexing" {
  source    = "../../modules/indexing"
  providers = { aws = aws }

  env                          = var.env
  name_prefix                  = local.name_prefix
  aws_region                   = var.region
  kms_key_arn                  = module.shared.kms_key_arn
  permission_boundary_arn      = module.shared.permission_boundary_arn
  log_retention_days           = var.log_retention_days
  vpc_id                       = local.network.vpc_id
  endpoint_security_group_id   = local.network.endpoint_security_group_id
  lambda_subnet_ids            = local.network.app_subnet_ids
  data_subnet_ids              = local.network.data_subnet_ids
  emulator                     = var.use_localstack
  processed_bucket             = module.ingestion.processed_bucket_name
  processed_bucket_arn         = module.ingestion.processed_bucket_arn
  documents_table              = local.documents_table_name
  opensearch_url               = var.opensearch_url
  embedding_base_url           = var.embedding_base_url
  embedding_api_key            = var.embedding_api_key
  embedding_timeout_seconds    = var.embedding_timeout_seconds
  embedding_cost_per_1k_tokens = var.embedding_cost_per_1k_tokens
  aws_endpoint_url             = var.localstack_endpoint
  otel_endpoint                = var.otel_endpoint
  lambda_package_path          = data.archive_file.lambda_code.output_path
  lambda_layer_path            = data.archive_file.lambda_deps.output_path
  retrieve_role_arn            = module.query.retrieve_role_arn
  retrieve_security_group_id   = module.query.retrieve_security_group_id
  tags                         = local.tags
}

module "answer" {
  source    = "../../modules/answer"
  providers = { aws = aws }

  env                        = var.env
  name_prefix                = local.name_prefix
  aws_region                 = var.region
  kms_key_arn                = module.shared.kms_key_arn
  permission_boundary_arn    = module.shared.permission_boundary_arn
  log_retention_days         = var.log_retention_days
  vpc_id                     = local.network.vpc_id
  endpoint_security_group_id = local.network.endpoint_security_group_id
  lambda_subnet_ids          = local.network.app_subnet_ids
  data_subnet_ids            = local.network.data_subnet_ids
  ecs_subnet_ids             = local.network.app_subnet_ids
  ecs_cluster_arn            = module.shared.ecs_cluster_arn
  emulator                   = var.use_localstack
  tags                       = local.tags

  lambda_package_path = data.archive_file.lambda_code.output_path
  lambda_layer_path   = data.archive_file.lambda_deps.output_path
  aws_endpoint_url    = var.localstack_endpoint
  otel_endpoint       = var.otel_endpoint

  audit_bucket     = module.shared.audit_bucket_name
  audit_bucket_arn = module.shared.audit_bucket_arn

  questions_table     = module.query.questions_table_name
  questions_table_arn = module.query.questions_table_arn
  quota_table         = module.query.quota_table_name
  quota_table_arn     = module.query.quota_table_arn

  queues = local.pipeline_queues
  upstream_function_arns = {
    pii_hydration   = module.query.pii_hydration_function_arn
    query_prep      = module.query.query_prep_function_arn
    retrieve        = module.query.retrieve_function_arn
    context_builder = module.query.context_builder_function_arn
  }

  valkey_url           = local.valkey_url
  valkey_password      = var.valkey_password
  answer_client_secret = var.answer_client_secret
  secret_arns          = module.shared.secret_arns

  llm_mode              = var.llm_mode
  llm_base_url          = var.llm_base_url
  llm_api_key           = var.llm_api_key
  llm_model             = var.llm_model
  llm_low_model         = var.llm_low_model
  nli_verify_enabled    = var.nli_verify_enabled
  llm_egress_subnet_ids = try(local.network.llm_egress_subnet_ids, [])
  llm_egress_cidrs      = var.llm_egress_cidrs

  classifier_model_bucket     = module.shared.classifier_models_bucket_name
  classifier_model_bucket_arn = module.shared.classifier_models_bucket_arn
  classifier_model_prefix     = var.classifier_model_prefix

  client_vpn_cidr      = var.client_vpn_cidr
  edge_certificate_arn = var.edge_certificate_arn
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
  value       = module.ingestion.raw_docs_created_rule_arn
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

output "temp_meta_table_name" {
  description = "Processing-record table name."
  value       = module.ingestion.temp_meta_table_name
}

output "temp_meta_table_arn" {
  description = "Processing-record table ARN."
  value       = module.ingestion.temp_meta_table_arn
}

output "temp_chunks_bucket_name" {
  description = "Temporary chunk bucket name."
  value       = module.ingestion.temp_chunks_bucket_name
}

output "processed_bucket_name" {
  description = "Processed document bucket name."
  value       = module.ingestion.processed_bucket_name
}

output "quarantine_bucket_name" {
  description = "Quarantine bucket name."
  value       = module.ingestion.quarantine_bucket_name
}

output "orchestrator_queue_name" {
  description = "Orchestrator FIFO queue name."
  value       = module.ingestion.orchestrator_queue_name
}

output "orchestrator_queue_url" {
  description = "Orchestrator FIFO queue URL."
  value       = module.ingestion.orchestrator_queue_url
}

output "orchestrator_queue_arn" {
  description = "Orchestrator FIFO queue ARN."
  value       = module.ingestion.orchestrator_queue_arn
}

output "pdf_queue_url" {
  description = "PDF worker FIFO queue URL."
  value       = module.ingestion.pdf_queue_url
}

output "pdf_queue_arn" {
  description = "PDF worker FIFO queue ARN."
  value       = module.ingestion.pdf_queue_arn
}

output "pii_queue_url" {
  description = "PII worker FIFO queue URL."
  value       = module.ingestion.pii_queue_url
}

output "pii_queue_arn" {
  description = "PII worker FIFO queue ARN."
  value       = module.ingestion.pii_queue_arn
}

output "temp_reg_queue_url" {
  description = "Promotion worker FIFO queue URL."
  value       = module.ingestion.temp_reg_queue_url
}

output "temp_reg_queue_arn" {
  description = "Promotion worker FIFO queue ARN."
  value       = module.ingestion.temp_reg_queue_arn
}

output "orchestrator_function_name" {
  description = "Orchestrator Lambda function name."
  value       = module.ingestion.orchestrator_function_name
}

output "orchestrator_function_arn" {
  description = "Orchestrator Lambda function ARN."
  value       = module.ingestion.orchestrator_function_arn
}

output "pdf_function_name" {
  description = "PDF worker Lambda function name."
  value       = module.ingestion.pdf_function_name
}

output "pdf_function_arn" {
  description = "PDF worker Lambda function ARN."
  value       = module.ingestion.pdf_function_arn
}

output "pii_function_name" {
  description = "PII worker Lambda function name."
  value       = module.ingestion.pii_function_name
}

output "pii_function_arn" {
  description = "PII worker Lambda function ARN."
  value       = module.ingestion.pii_function_arn
}

output "temp_reg_function_name" {
  description = "Promotion worker Lambda function name."
  value       = module.ingestion.temp_reg_function_name
}

output "temp_reg_function_arn" {
  description = "Promotion worker Lambda function ARN."
  value       = module.ingestion.temp_reg_function_arn
}

output "orchestrator_log_group_name" {
  description = "Orchestrator CloudWatch log group name."
  value       = module.ingestion.orchestrator_log_group_name
}

output "pdf_log_group_name" {
  description = "PDF worker CloudWatch log group name."
  value       = module.ingestion.pdf_log_group_name
}

output "pii_log_group_name" {
  description = "PII worker CloudWatch log group name."
  value       = module.ingestion.pii_log_group_name
}

output "temp_reg_log_group_name" {
  description = "Promotion worker CloudWatch log group name."
  value       = module.ingestion.temp_reg_log_group_name
}

output "pii_map_table_name" {
  description = "PII entity registry table name."
  value       = module.ingestion.pii_map_table_name
}

output "pii_map_table_arn" {
  description = "PII entity registry table ARN."
  value       = module.ingestion.pii_map_table_arn
}

output "pii_worker_ecr_repository_url" {
  description = "PII redaction worker image repository."
  value       = module.ingestion.pii_worker_ecr_repository_url
}

output "pii_worker_ecs_service_name" {
  description = "PII redaction ECS service name."
  value       = module.ingestion.pii_worker_ecs_service_name
}

output "pii_worker_ecs_task_definition_arn" {
  description = "PII redaction ECS task definition ARN."
  value       = module.ingestion.pii_worker_ecs_task_definition_arn
}

output "ner_ecr_repository_url" {
  description = "NER model image repository."
  value       = module.ingestion.ner_ecr_repository_url
}

output "ner_endpoint_name" {
  description = "SageMaker NER endpoint name in prod; null locally."
  value       = module.ingestion.ner_endpoint_name
}

output "chunks_table_name" {
  description = "Chunk and embedding-cache table name."
  value       = module.indexing.chunks_table_name
}

output "chunks_table_arn" {
  description = "Chunk and embedding-cache table ARN."
  value       = module.indexing.chunks_table_arn
}

output "indexing_queue_name" {
  description = "Standard indexing queue name."
  value       = module.indexing.indexing_queue_name
}

output "indexing_queue_url" {
  description = "Standard indexing queue URL."
  value       = module.indexing.indexing_queue_url
}

output "indexing_queue_arn" {
  description = "Standard indexing queue ARN."
  value       = module.indexing.indexing_queue_arn
}

output "embedding_queue_name" {
  description = "Embedding FIFO queue name."
  value       = module.indexing.embedding_queue_name
}

output "embedding_queue_url" {
  description = "Embedding FIFO queue URL."
  value       = module.indexing.embedding_queue_url
}

output "embedding_queue_arn" {
  description = "Embedding FIFO queue ARN."
  value       = module.indexing.embedding_queue_arn
}

output "index_writer_queue_name" {
  description = "Index-writer FIFO queue name."
  value       = module.indexing.index_writer_queue_name
}

output "index_writer_queue_url" {
  description = "Index-writer FIFO queue URL."
  value       = module.indexing.index_writer_queue_url
}

output "index_writer_queue_arn" {
  description = "Index-writer FIFO queue ARN."
  value       = module.indexing.index_writer_queue_arn
}

output "manifest_processed_rule_arn" {
  description = "EventBridge rule ARN matching FileProcessed manifests."
  value       = module.indexing.manifest_processed_rule_arn
}

output "coordinator_function_name" {
  description = "Indexing coordinator Lambda function name."
  value       = module.indexing.coordinator_function_name
}

output "embedding_function_name" {
  description = "Embedding worker Lambda function name."
  value       = module.indexing.embedding_function_name
}

output "index_writer_function_name" {
  description = "Index writer Lambda function name."
  value       = module.indexing.index_writer_function_name
}

output "coordinator_log_group_name" {
  description = "Indexing coordinator log group name."
  value       = module.indexing.coordinator_log_group_name
}

output "embedding_log_group_name" {
  description = "Embedding worker log group name."
  value       = module.indexing.embedding_log_group_name
}

output "index_writer_log_group_name" {
  description = "Index writer log group name."
  value       = module.indexing.index_writer_log_group_name
}

output "opensearch_security_group_id" {
  description = "OpenSearch security group id; the retrieve ingress is added in C5."
  value       = module.indexing.opensearch_security_group_id
}

output "opensearch_url" {
  description = "OpenSearch URL used by the index writer."
  value       = module.indexing.opensearch_url
}

output "opensearch_domain_endpoint" {
  description = "Managed OpenSearch domain endpoint in prod; null locally."
  value       = module.indexing.opensearch_domain_endpoint
}

output "questions_table_name" {
  description = "Question-record table name."
  value       = module.query.questions_table_name
}

output "questions_table_arn" {
  description = "Question-record table ARN."
  value       = module.query.questions_table_arn
}

output "quota_table_name" {
  description = "Quota table name."
  value       = module.query.quota_table_name
}

output "quota_table_arn" {
  description = "Quota table ARN."
  value       = module.query.quota_table_arn
}

output "feedback_table_name" {
  description = "Feedback table name."
  value       = module.query.feedback_table_name
}

output "feedback_table_arn" {
  description = "Feedback table ARN."
  value       = module.query.feedback_table_arn
}

output "pipeline_queue_urls" {
  description = "Query and answer pipeline FIFO queue URLs keyed by hop."
  value       = module.answer.pipeline_queue_urls
}

output "pipeline_queue_arns" {
  description = "Query and answer pipeline FIFO queue ARNs keyed by hop."
  value       = module.answer.pipeline_queue_arns
}

output "pipeline_dlq_urls" {
  description = "Query and answer pipeline dead-letter queue URLs keyed by hop."
  value       = module.answer.pipeline_dlq_urls
}

output "bff_function_name" {
  description = "Query BFF Lambda function name."
  value       = module.query.bff_function_name
}

output "bff_function_arn" {
  description = "Query BFF Lambda function ARN."
  value       = module.query.bff_function_arn
}

output "answer_function_name" {
  description = "Answer worker Lambda function name."
  value       = module.answer.answer_function_name
}

output "answer_function_arn" {
  description = "Answer worker Lambda function ARN."
  value       = module.answer.answer_function_arn
}

output "pii_hydration_function_name" {
  description = "PII hydration Lambda function name."
  value       = module.query.pii_hydration_function_name
}

output "query_prep_function_name" {
  description = "Query preparation Lambda function name."
  value       = module.query.query_prep_function_name
}

output "retrieve_function_name" {
  description = "Retrieval Lambda function name."
  value       = module.query.retrieve_function_name
}

output "context_builder_function_name" {
  description = "Context builder Lambda function name."
  value       = module.query.context_builder_function_name
}

output "edge_ecr_repository_url" {
  description = "Edge streaming image repository."
  value       = module.answer.edge_ecr_repository_url
}

output "edge_ecs_service_name" {
  description = "Edge streaming ECS service name in prod; null locally."
  value       = module.answer.edge_ecs_service_name
}

output "edge_alb_dns_name" {
  description = "Internal edge ALB DNS name in prod; null locally."
  value       = module.answer.edge_alb_dns_name
}

output "valkey_endpoint" {
  description = "Serverless Valkey endpoint address in prod; null locally."
  value       = module.answer.valkey_endpoint
}

output "glossary_table_name" {
  description = "Versioned static glossary table name."
  value       = module.query.glossary_table_name
}

output "glossary_table_arn" {
  description = "Versioned static glossary table ARN."
  value       = module.query.glossary_table_arn
}

output "glossary_seed_role_arn" {
  description = "Role that may write glossary items."
  value       = module.query.glossary_seed_role_arn
}

output "classifier_models_bucket_name" {
  description = "Versioned classifier model store bucket name."
  value       = module.shared.classifier_models_bucket_name
}

output "classifier_models_bucket_arn" {
  description = "Versioned classifier model store bucket ARN."
  value       = module.shared.classifier_models_bucket_arn
}
