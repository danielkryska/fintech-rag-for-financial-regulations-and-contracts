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
  description = "Shared KMS key for S3, DynamoDB, SQS, ECR, and logs."
  type        = string
}

variable "pii_kms_key_arn" {
  description = "Dedicated KMS key for the PII entity registry."
  type        = string
}

variable "pii_key_alias" {
  description = "KMS alias the PII worker uses to wrap registry data keys."
  type        = string
}

variable "ecs_cluster_arn" {
  description = "Shared ECS cluster ARN for the PII redaction worker."
  type        = string
}

variable "ecs_subnet_ids" {
  description = "Application subnet ids for the PII redaction Fargate task."
  type        = list(string)
}

variable "emulator" {
  description = "Run against MiniStack; disables the SageMaker NER endpoint."
  type        = bool
  default     = true
}

variable "ner_url" {
  description = "Base URL of the NER provider the PII worker calls."
  type        = string
  default     = "http://ner-service:8000"
}

variable "ner_timeout_seconds" {
  description = "HTTP timeout for one NER request."
  type        = number
  default     = 10
}

variable "ner_model_image_uri" {
  description = "SageMaker NER container image; empty uses the NER ECR repository."
  type        = string
  default     = ""
}

variable "ner_instance_type" {
  description = "SageMaker instance type for the NER endpoint."
  type        = string
  default     = "ml.m5.large"
}

variable "pii_worker_image_tag" {
  description = "Image tag deployed to the PII redaction ECS service."
  type        = string
  default     = "latest"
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
  description = "VPC id for the ingestion worker security group."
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

variable "s3_vpc_endpoint_id" {
  description = "S3 gateway endpoint id used by the bucket SourceVpce deny."
  type        = string
  default     = ""
}

variable "enforce_vpce" {
  description = "Deny bucket requests that do not arrive through the S3 VPC endpoint."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}

variable "lambda_package_path" {
  description = "Handler zip built by `make lambda-build`."
  type        = string
}

variable "lambda_layer_path" {
  description = "Dependency-layer zip built by `make lambda-build`, including the tiktoken cache."
  type        = string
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

variable "raw_docs_bucket" {
  description = "Registration bucket name owned by the query module."
  type        = string
}

variable "file_reg_queue_name" {
  description = "Registration queue name owned by the query module; the raw-docs rule targets it."
  type        = string
}

variable "documents_table" {
  description = "Document metadata table name owned by the query module."
  type        = string
}

variable "audit_bucket" {
  description = "Shared WORM audit bucket name."
  type        = string
}

variable "audit_bucket_arn" {
  description = "Shared WORM audit bucket ARN."
  type        = string
}

variable "access_logs_bucket" {
  description = "Shared S3 access-log bucket name."
  type        = string
}

variable "worm_retention_days" {
  description = "Object Lock retention for rag-processed in prod."
  type        = number
  default     = 365
}

variable "temp_meta_ttl_days" {
  description = "TTL applied to rag-temp-meta processing records."
  type        = number
  default     = 7
}
