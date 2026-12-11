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
  description = "Shared KMS key for SQS, DynamoDB, S3, ECR, and logs."
  type        = string
}

variable "permission_boundary_arn" {
  description = "Permission boundary applied to every role in this module."
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch retention for the answer and edge log groups."
  type        = number
  default     = 90
}

variable "vpc_id" {
  description = "VPC id for the answer and edge security groups."
  type        = string
}

variable "endpoint_security_group_id" {
  description = "VPC interface-endpoint security group id."
  type        = string
}

variable "lambda_subnet_ids" {
  description = "Application subnet ids for the prod answer Lambda VPC config; empty locally."
  type        = list(string)
  default     = []
}

variable "data_subnet_ids" {
  description = "Data subnet ids for the prod Valkey cache; empty locally."
  type        = list(string)
  default     = []
}

variable "ecs_subnet_ids" {
  description = "Application subnet ids for the edge ECS service and ALB."
  type        = list(string)
  default     = []
}

variable "ecs_cluster_arn" {
  description = "Shared ECS cluster ARN for the edge streaming service."
  type        = string
}

variable "emulator" {
  description = "Run against MiniStack; the compose Valkey and edge containers replace ECS and ElastiCache."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}

variable "lambda_package_path" {
  description = "Handler zip built by the environment root."
  type        = string
}

variable "lambda_layer_path" {
  description = "Dependency-layer zip built by the environment root."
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

variable "audit_bucket" {
  description = "Shared WORM audit bucket name."
  type        = string
}

variable "audit_bucket_arn" {
  description = "Shared WORM audit bucket ARN."
  type        = string
}

variable "questions_table" {
  description = "Question-record table name created by the query module."
  type        = string
}

variable "questions_table_arn" {
  description = "Question-record table ARN created by the query module."
  type        = string
}

variable "quota_table" {
  description = "Quota-table name created by the query module."
  type        = string
}

variable "quota_table_arn" {
  description = "Quota-table ARN created by the query module."
  type        = string
}

variable "queues" {
  description = "Pipeline FIFO queues keyed by hop; name is the full queue name, visibility the timeout."
  type = map(object({
    name       = string
    visibility = number
  }))
}

variable "upstream_function_arns" {
  description = "Query-path consumer Lambda ARNs keyed by hop (pii_hydration, query_prep, retrieve, context_builder)."
  type        = map(string)
}

variable "valkey_url" {
  description = "Valkey URL used locally, with the compose service host and password."
  type        = string
  sensitive   = true
}

variable "valkey_password" {
  description = "Valkey auth token; used to build the prod TLS URL."
  type        = string
  sensitive   = true
  default     = ""
}

variable "client_vpn_cidr" {
  description = "Corporate VPN CIDR allowed to reach the internal edge ALB."
  type        = string
  default     = "10.0.0.0/8"

  validation {
    condition     = var.client_vpn_cidr != "0.0.0.0/0"
    error_message = "The edge ALB must not be open to the internet."
  }
}

variable "edge_certificate_arn" {
  description = "ACM certificate for the internal edge ALB HTTPS listener; empty leaves the listener uncreated."
  type        = string
  default     = ""
}

variable "edge_image_tag" {
  description = "Image tag deployed to the edge ECS service."
  type        = string
  default     = "latest"
}

variable "quota_user_capacity" {
  description = "Per-user token-bucket capacity."
  type        = number
  default     = 50000
}

variable "quota_user_refill_per_second" {
  description = "Per-user token-bucket refill rate."
  type        = number
  default     = 2.3
}

variable "quota_tenant_capacity" {
  description = "Per-tenant token-bucket capacity."
  type        = number
  default     = 2000000
}

variable "quota_tenant_refill_per_second" {
  description = "Per-tenant token-bucket refill rate."
  type        = number
  default     = 60
}

variable "answer_audience" {
  description = "Audience the answer worker verifies on the on-behalf-of token."
  type        = string
  default     = "rag-answer"
}

variable "edge_audience" {
  description = "Audience the edge service verifies on the browser token."
  type        = string
  default     = "rag-edge"
}

variable "edge_idle_timeout_seconds" {
  description = "SSE idle timeout after the last stream event."
  type        = number
  default     = 30
}

variable "edge_keepalive_seconds" {
  description = "SSE keepalive cadence."
  type        = number
  default     = 10
}

variable "stream_read_block_ms" {
  description = "XREAD BLOCK value in milliseconds."
  type        = number
  default     = 15000
}

variable "answer_stream_maxlen" {
  description = "Maximum entries retained per answer stream."
  type        = number
  default     = 2000
}

variable "answer_stream_ttl_seconds" {
  description = "Answer stream TTL once the worker finishes."
  type        = number
  default     = 3600
}

variable "cancel_ttl_seconds" {
  description = "TTL on the cancel key."
  type        = number
  default     = 3600
}

variable "llm_mode" {
  description = "LLM client mode: openai for the configured endpoint."
  type        = string
  default     = "openai"

  validation {
    condition     = contains(["test_double", "openai"], var.llm_mode)
    error_message = "llm_mode must be test_double or openai."
  }
}

variable "llm_base_url" {
  description = "OpenAI-standard chat-completions base URL."
  type        = string
  default     = "http://localhost:11434/v1"
}

variable "llm_api_key" {
  description = "LLM API key; set out of band from rag/<env>/llm/api-key."
  type        = string
  sensitive   = true
  default     = ""
}

variable "llm_model" {
  description = "Standard-tier LLM model id."
  type        = string
  default     = "llama3.2:3b"
}

variable "llm_low_model" {
  description = "Low-tier LLM model id used for escalation."
  type        = string
  default     = "llama3.2:3b"
}

variable "nli_verify_enabled" {
  description = "Load the NLI claim verifier from the classifier model store."
  type        = bool
  default     = false
}

variable "classifier_model_bucket" {
  description = "Classifier model store bucket name."
  type        = string
}

variable "classifier_model_bucket_arn" {
  description = "Classifier model store bucket ARN."
  type        = string
}

variable "classifier_model_prefix" {
  description = "Key prefix inside the classifier model store; empty reads the bucket root."
  type        = string
  default     = ""
}

variable "llm_egress_subnet_ids" {
  description = "Private subnets with the single LLM egress route; empty locally."
  type        = list(string)
  default     = []
}

variable "llm_egress_cidrs" {
  description = "Approved LLM endpoint CIDRs the answer worker may reach; empty locally."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.llm_egress_cidrs, "0.0.0.0/0")
    error_message = "The LLM egress allowlist must name the approved hosts, not the internet."
  }
}

variable "llm_timeout_seconds" {
  description = "HTTP timeout for one LLM call."
  type        = number
  default     = 30
}

variable "llm_cost_in_per_1k" {
  description = "Input cost per 1,000 tokens."
  type        = number
  default     = 0
}

variable "llm_cost_out_per_1k" {
  description = "Output cost per 1,000 tokens."
  type        = number
  default     = 0
}

variable "answer_prompt_version" {
  description = "Prompt version recorded in the final audit."
  type        = string
  default     = "answer-v1"
}

variable "oidc_issuer" {
  description = "Public token issuer; must match the tokens' iss."
  type        = string
  default     = "http://localhost:8080/realms/rag"
}

variable "oidc_jwks_url" {
  description = "JWKS URL reachable from the worker runtime."
  type        = string
  default     = "http://keycloak:8080/realms/rag/protocol/openid-connect/certs"
}

variable "oidc_token_url" {
  description = "Token endpoint reachable from the worker runtime."
  type        = string
  default     = "http://keycloak:8080/realms/rag/protocol/openid-connect/token"
}

variable "oidc_jwks_cache_seconds" {
  description = "JWKS cache lifetime in seconds."
  type        = number
  default     = 600
}

variable "oidc_azp_allowlist" {
  description = "Comma-separated authorized-party allowlist for the edge verifier."
  type        = string
  default     = "rag-web,rag-eval-user"
}

variable "answer_client_secret" {
  description = "Keycloak client secret for the rag-answer exchange client."
  type        = string
  sensitive   = true
}

variable "secret_arns" {
  description = "Secrets Manager container ARNs by short name."
  type        = map(string)
  default     = {}
}
