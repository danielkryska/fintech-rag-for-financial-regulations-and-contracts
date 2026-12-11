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

variable "questions_table_name" {
  description = "Question-record table name (PK is the msgId value)."
  type        = string
}

variable "quota_table_name" {
  description = "Quota table name (PK is the bucket or usage-marker key)."
  type        = string
}

variable "feedback_table_name" {
  description = "Feedback table name (PK msgId, SK userId)."
  type        = string
}

variable "chunks_table_name" {
  description = "Chunk table name; the BFF and context builder read it."
  type        = string
  default     = "rag-chunks"
}

variable "pii_map_table_name" {
  description = "PII entity registry table name owned by the ingestion module."
  type        = string
}

variable "pii_map_table_arn" {
  description = "PII entity registry table ARN owned by the ingestion module."
  type        = string
}

variable "pii_key_alias" {
  description = "KMS alias the hydration and context-builder workers use."
  type        = string
}

variable "pii_kms_key_arn" {
  description = "Dedicated PII KMS key ARN."
  type        = string
}

variable "pii_hydration_queue_url" {
  description = "PII hydration FIFO queue URL."
  type        = string
}

variable "pii_hydration_queue_arn" {
  description = "PII hydration FIFO queue ARN."
  type        = string
}

variable "query_prep_queue_url" {
  description = "Query preparation FIFO queue URL."
  type        = string
}

variable "query_prep_queue_arn" {
  description = "Query preparation FIFO queue ARN."
  type        = string
}

variable "retrieve_queue_url" {
  description = "Retrieval FIFO queue URL."
  type        = string
}

variable "retrieve_queue_arn" {
  description = "Retrieval FIFO queue ARN."
  type        = string
}

variable "context_builder_queue_url" {
  description = "Context builder FIFO queue URL."
  type        = string
}

variable "context_builder_queue_arn" {
  description = "Context builder FIFO queue ARN."
  type        = string
}

variable "answer_queue_url" {
  description = "Answer worker FIFO queue URL."
  type        = string
}

variable "answer_queue_arn" {
  description = "Answer worker FIFO queue ARN."
  type        = string
}

variable "bff_client_secret" {
  description = "Keycloak client secret for rag-bff."
  type        = string
  sensitive   = true
}

variable "pii_hydration_client_secret" {
  description = "Keycloak client secret for rag-pii-hydration."
  type        = string
  sensitive   = true
}

variable "query_prep_client_secret" {
  description = "Keycloak client secret for rag-query-prep."
  type        = string
  sensitive   = true
}

variable "retrieve_client_secret" {
  description = "Keycloak client secret for rag-retrieve."
  type        = string
  sensitive   = true
}

variable "context_builder_client_secret" {
  description = "Keycloak client secret for rag-context-builder."
  type        = string
  sensitive   = true
}

variable "secret_arns" {
  description = "Secrets Manager container ARNs by short name."
  type        = map(string)
  default     = {}
}

variable "ner_url" {
  description = "Base URL of the NER provider the hydration worker calls."
  type        = string
  default     = "http://ner-service:8000"
}

variable "ner_timeout_seconds" {
  description = "HTTP timeout for one NER request."
  type        = number
  default     = 10
}

variable "embedding_model" {
  description = "Embedding model id used to embed the query."
  type        = string
  default     = "bge-m3"
}

variable "embedding_base_url" {
  description = "OpenAI/Ollama-compatible embedding endpoint."
  type        = string
  default     = "http://host.docker.internal:11434/v1"
}

variable "embedding_api_key" {
  description = "Embedding endpoint key; Ollama ignores it."
  type        = string
  sensitive   = true
  default     = "local-embedding-key"
}

variable "embedding_timeout_seconds" {
  description = "HTTP timeout for one embedding call."
  type        = number
  default     = 30
}

variable "embedding_cost_per_1k_tokens" {
  description = "Accounting cost per 1,000 embedding tokens."
  type        = number
  default     = 0
}

variable "question_record_ttl_seconds" {
  description = "TTL on a question record."
  type        = number
  default     = 86400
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

variable "quota_reserve_tokens" {
  description = "Tokens reserved at intake."
  type        = number
  default     = 1000
}

variable "prompt_budget_tokens" {
  description = "Context-builder prompt budget."
  type        = number
  default     = 6000
}

variable "private_tenant" {
  description = "Whether the tenant requires the private prompt profile."
  type        = bool
  default     = false
}

variable "glossary_table_name" {
  description = "Versioned static glossary table name."
  type        = string
}

variable "glossary_version" {
  description = "Glossary version the query preparation worker reads; matches the committed fixture."
  type        = number
  default     = 1
}

variable "glossary_cache_seconds" {
  description = "Glossary cache lifetime in the query preparation worker."
  type        = number
  default     = 300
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

variable "llm_mode" {
  description = "LLM client mode for the query rewrite: test_double or openai."
  type        = string
  default     = "openai"

  validation {
    condition     = contains(["test_double", "openai"], var.llm_mode)
    error_message = "llm_mode must be test_double or openai."
  }
}

variable "llm_base_url" {
  description = "OpenAI-standard chat-completions base URL used for the one query rewrite."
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
  description = "LLM model id used for the query rewrite."
  type        = string
  default     = "llama3.2:3b"
}

variable "llm_timeout_seconds" {
  description = "HTTP timeout for the query rewrite."
  type        = number
  default     = 30
}

variable "rerank_url" {
  description = "TEI reranker base URL used by the local profile."
  type        = string
  default     = "http://rerank:8080"
}

variable "rerank_timeout_ms" {
  description = "Local reranker timeout; the AWS profile uses 300 ms."
  type        = number
  default     = 2000
}

variable "rerank_bedrock_model_arn" {
  description = "Optional Bedrock rerank model ARN overriding amazon.rerank-v1:0."
  type        = string
  default     = ""
}

variable "opensearch_knn_ef_search" {
  description = "HNSW ef_search used by every dense query."
  type        = number
  default     = 100
}

variable "opensearch_query_timeout_ms" {
  description = "Timeout applied to every OpenSearch query."
  type        = number
  default     = 500
}

variable "retrieval_dense_only" {
  description = "Dense-only debug path; must stay false in deployed profiles."
  type        = bool
  default     = false

  validation {
    condition     = var.env != "prod" || !var.retrieval_dense_only
    error_message = "retrieval_dense_only is a local debug path and must be false in prod."
  }
}

variable "llm_egress_subnet_ids" {
  description = "Private subnets with the single LLM egress route; empty locally."
  type        = list(string)
  default     = []
}

variable "llm_egress_cidrs" {
  description = "Approved LLM endpoint CIDRs the retrieve worker may reach; empty locally."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.llm_egress_cidrs, "0.0.0.0/0")
    error_message = "The LLM egress allowlist must name the approved hosts, not the internet."
  }
}
