variable "env" {
  description = "Environment name (local or prod)."
  type        = string

  validation {
    condition     = contains(["local", "prod"], var.env)
    error_message = "env must be local or prod."
  }
}

variable "name_prefix" {
  description = "Resource name prefix."
  type        = string
  default     = "rag"
}

variable "aws_region" {
  description = "AWS region for resource ARNs and the Lambda runtime."
  type        = string
  default     = "eu-central-1"
}

variable "kms_key_arn" {
  description = "Shared KMS key for DynamoDB, SQS, logs, and OpenSearch at rest."
  type        = string
}

variable "permission_boundary_arn" {
  description = "Permission boundary applied to every role in this module."
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch retention for the worker log groups."
  type        = number
  default     = 90
}

variable "vpc_id" {
  description = "VPC id for the worker and OpenSearch security groups."
  type        = string
}

variable "endpoint_security_group_id" {
  description = "VPC interface-endpoint security group id."
  type        = string
}

variable "lambda_subnet_ids" {
  description = "Application subnet ids for the prod Lambda VPC config; empty locally."
  type        = list(string)
  default     = []
}

variable "data_subnet_ids" {
  description = "Data subnet ids for the prod OpenSearch domain; empty locally."
  type        = list(string)
  default     = []
}

variable "emulator" {
  description = "Run against MiniStack; the compose OpenSearch container replaces the managed domain."
  type        = bool
  default     = true
}

variable "retrieve_role_arn" {
  description = "Retrieve worker role ARN added to the OpenSearch access policy when C5 lands; empty disables the statement."
  type        = string
  default     = ""
}

variable "retrieve_access_enabled" {
  description = "Add the retrieve worker's OpenSearch access policy statement and security-group rules. Plan-known so the count does not depend on the retrieve module's apply-time output."
  type        = bool
  default     = true
}

variable "retrieve_security_group_id" {
  description = "Retrieve worker security group id allowed to reach OpenSearch when C5 lands; empty disables the rule."
  type        = string
  default     = ""
}

variable "processed_bucket" {
  description = "rag-processed bucket name owned by the ingestion module."
  type        = string
}

variable "processed_bucket_arn" {
  description = "rag-processed bucket ARN owned by the ingestion module."
  type        = string
}

variable "documents_table" {
  description = "Document metadata table name owned by the query module."
  type        = string
}

variable "opensearch_url" {
  description = "OpenSearch URL reachable from the Lambda runtime when the emulator runs the compose container."
  type        = string
  default     = "http://opensearch:9200"
}

variable "embedding_base_url" {
  description = "OpenAI/Ollama-compatible embedding endpoint for the local profile (ADR-0023)."
  type        = string
  default     = "http://host.docker.internal:11434/v1"
}

variable "embedding_api_key" {
  description = "Local embedding endpoint key; Ollama ignores it and prod uses Bedrock IAM instead."
  type        = string
  default     = "local-embedding-key"
}

variable "embedding_timeout_seconds" {
  description = "HTTP timeout for one embedding call."
  type        = number
  default     = 30
}

variable "embedding_cost_per_1k_tokens" {
  description = "Cost per 1,000 embedding tokens used for accounting; zero for the local model."
  type        = number
  default     = 0
}

variable "embedding_model" {
  description = "Embedding model id; empty selects bge-m3 locally and Titan v2 in prod."
  type        = string
  default     = ""
}

variable "opensearch_timeout_seconds" {
  description = "HTTP timeout for one OpenSearch request."
  type        = number
  default     = 10
}

variable "chunks_index_alias" {
  description = "Read alias of the chunk index."
  type        = string
  default     = "rag-chunks"
}

variable "chunks_index_write_alias" {
  description = "Write alias of the chunk index."
  type        = string
  default     = "rag-chunks-write"
}

variable "chunks_index_version" {
  description = "Physical index version stamp used by the writer."
  type        = number
  default     = 1
}

variable "index_template_path" {
  description = "Index template path; empty reads the packaged template."
  type        = string
  default     = ""
}

variable "index_number_of_replicas" {
  description = "Replica count override; null selects 0 locally and 2 in prod."
  type        = number
  default     = null
}

variable "index_old_version_retention_days" {
  description = "Days the rebuild keeps the previous physical index."
  type        = number
  default     = 7
}

variable "aws_endpoint_url" {
  description = "MiniStack endpoint for the Lambda runtime."
  type        = string
  default     = "http://localhost:4566"
}

variable "otel_endpoint" {
  description = "OTLP endpoint reachable from the Lambda runtime."
  type        = string
  default     = "http://otel-collector:4317"
}

variable "lambda_package_path" {
  description = "Handler zip built by the environment root."
  type        = string
}

variable "lambda_layer_path" {
  description = "Dependency-layer zip built by the environment root."
  type        = string
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
