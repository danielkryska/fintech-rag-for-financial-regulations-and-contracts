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

variable "kms_key_arn" {
  description = "Shared KMS key for S3, DynamoDB, SQS, logs, and secrets."
  type        = string
}

variable "permission_boundary_arn" {
  description = "Permission boundary applied to every role in this module."
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch retention for Lambda and API access logs."
  type        = number
  default     = 90
}

variable "cors_allow_origin" {
  description = "Browser origin allowed by CORS (the Vite dev server locally)."
  type        = string
  default     = "http://localhost:5173"
}

variable "local_throttle_rate_limit" {
  description = "Steady-state request rate per second in local."
  type        = number
  default     = 100
}

variable "local_throttle_burst_limit" {
  description = "Burst request limit in local."
  type        = number
  default     = 200
}

variable "prod_throttle_rate_limit" {
  description = "Steady-state request rate per second in prod (drawing: 10,000 rps)."
  type        = number
  default     = 10000
}

variable "prod_throttle_burst_limit" {
  description = "Burst request limit in prod."
  type        = number
  default     = 20000
}

variable "vpc_endpoint_ids" {
  description = "execute-api VPC endpoint ids used by the PRIVATE endpoint in prod."
  type        = list(string)
  default     = []
}

variable "vpc_id" {
  description = "VPC id for the Lambda security groups."
  type        = string
}

variable "endpoint_security_group_id" {
  description = "VPC interface-endpoint security group id."
  type        = string
}

variable "opensearch_security_group_id" {
  description = "OpenSearch security group id in prod; empty locally."
  type        = string
  default     = ""
}

variable "lambda_subnet_ids" {
  description = "Application subnet ids for the prod Lambda VPC config; empty locally."
  type        = list(string)
  default     = []
}

variable "s3_vpc_endpoint_id" {
  description = "S3 gateway endpoint id used by the raw-bucket SourceVpce deny."
  type        = string
  default     = ""
}

variable "enforce_vpce" {
  description = "Deny raw-bucket requests that do not arrive through the S3 VPC endpoint."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}

variable "lambda_package_path" {
  description = "Zip artifact built by `make lambda-build`; shared by both handlers."
  type        = string
}

variable "lambda_layer_path" {
  description = "Zip artifact holding the third-party runtime dependencies, built by `make lambda-build`."
  type        = string
}

variable "aws_endpoint_url" {
  description = "MiniStack endpoint for the Lambda runtime (localhost:4566 inside MiniStack)."
  type        = string
  default     = "http://localhost:4566"
}

variable "keycloak_internal_url" {
  description = "Keycloak URL reachable from the Lambda runtime (compose-internal)."
  type        = string
  default     = "http://keycloak:8080"
}

variable "oidc_issuer" {
  description = "Public token issuer; must match the tokens' iss."
  type        = string
  default     = "http://localhost:8080/realms/rag"
}

variable "oidc_jwks_url" {
  description = "JWKS URL reachable from the authorizer runtime."
  type        = string
  default     = "http://keycloak:8080/realms/rag/protocol/openid-connect/certs"
}

variable "oidc_audience" {
  description = "Audience the authorizer requires on web tokens."
  type        = string
  default     = "rag-bff"
}

variable "oidc_azp_allowlist" {
  description = "Comma-separated authorized-party allowlist for the authorizer."
  type        = string
  default     = "rag-web,rag-eval-user"
}

variable "keycloak_admin" {
  description = "Keycloak admin username for the file service directory lookup."
  type        = string
  default     = "admin"
}

variable "keycloak_admin_password" {
  description = "Keycloak admin password; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "opensearch_url" {
  description = "OpenSearch URL reachable from the Lambda runtime (compose service locally)."
  type        = string
  default     = "http://opensearch:9200"
}

variable "file_index_name" {
  description = "File-name index name; the file service creates it lazily."
  type        = string
  default     = "rag-files"
}

variable "otel_endpoint" {
  description = "OTLP endpoint reachable from the Lambda runtime."
  type        = string
  default     = "http://otel-collector:4317"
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

variable "processed_bucket" {
  description = "rag-processed bucket name owned by the ingestion module."
  type        = string
}

variable "processed_bucket_arn" {
  description = "rag-processed bucket ARN owned by the ingestion module."
  type        = string
}

variable "enable_file_reg_event_source" {
  description = "Create the rag-file-reg -> file-service event source mapping."
  type        = bool
  default     = true
}

variable "temp_meta_table_name" {
  description = "Processing-record table name used by the retry route."
  type        = string
}

variable "temp_meta_table_arn" {
  description = "Processing-record table ARN used by the retry route IAM policy."
  type        = string
}

variable "temp_meta_ttl_days" {
  description = "TTL applied to retry-reset processing records."
  type        = number
  default     = 7
}

variable "orchestrator_queue_url" {
  description = "Orchestrator FIFO queue URL used by registration and retry."
  type        = string
}

variable "orchestrator_queue_arn" {
  description = "Orchestrator FIFO queue ARN."
  type        = string
}

variable "pdf_queue_url" {
  description = "PDF worker FIFO queue URL used by retry."
  type        = string
}

variable "pdf_queue_arn" {
  description = "PDF worker FIFO queue ARN."
  type        = string
}

variable "pii_queue_url" {
  description = "PII worker FIFO queue URL used by retry."
  type        = string
}

variable "pii_queue_arn" {
  description = "PII worker FIFO queue ARN."
  type        = string
}

variable "temp_reg_queue_url" {
  description = "Promotion worker FIFO queue URL used by retry."
  type        = string
}

variable "temp_reg_queue_arn" {
  description = "Promotion worker FIFO queue ARN."
  type        = string
}

variable "ingest_client_secret" {
  description = "Keycloak client secret for the rag-ingest service identity."
  type        = string
  sensitive   = true
}

variable "raw_docs_created_rule_arn" {
  description = "EventBridge rule ARN the raw-docs queue policy trusts."
  type        = string
}
