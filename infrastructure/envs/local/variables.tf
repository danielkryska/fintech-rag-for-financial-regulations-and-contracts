variable "env" {
  description = "Environment name (the v1 environment is local)."
  type        = string
  default     = "local"

  validation {
    condition     = contains(["local", "prod"], var.env)
    error_message = "env must be local or prod."
  }
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-central-1"
}

variable "use_localstack" {
  description = "Point the AWS provider at the MiniStack emulator."
  type        = bool
  default     = true
}

variable "localstack_endpoint" {
  description = "MiniStack endpoint."
  type        = string
  default     = "http://localhost:4566"
}

variable "state_bucket" {
  description = "Terraform state bucket created by the network root."
  type        = string
  default     = "rag-tfstate-local"
}

variable "kms_deletion_window_in_days" {
  description = "KMS key deletion window."
  type        = number
  default     = 7
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days."
  type        = number
  default     = 7
}

variable "access_log_retention_days" {
  description = "S3 access log retention in days."
  type        = number
  default     = 7
}

variable "worm_retention_days" {
  description = "Object Lock retention for rag-audit."
  type        = number
  default     = 1
}

variable "enforce_vpce" {
  description = "Deny S3 requests that do not arrive through the S3 VPC endpoint."
  type        = bool
  default     = false
}

variable "secrets" {
  description = "Secrets Manager containers to create (short name => description)."
  type        = map(string)
  default     = {}
}

variable "cors_allow_origin" {
  description = "Browser origin allowed by the files API CORS configuration."
  type        = string
  default     = "http://localhost:5173"
}

variable "keycloak_admin" {
  description = "Keycloak admin username used by the file service directory lookup."
  type        = string
  default     = "admin"
}

variable "keycloak_admin_password" {
  description = "Keycloak admin password; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "ingest_client_secret" {
  description = "Keycloak rag-ingest client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "opensearch_url" {
  description = "OpenSearch URL reachable from the Lambda runtime."
  type        = string
  default     = "http://opensearch:9200"
}

variable "embedding_base_url" {
  description = "OpenAI/Ollama-compatible embedding endpoint reachable from the Lambda runtime."
  type        = string
  default     = "http://host.docker.internal:11434/v1"
}

variable "embedding_api_key" {
  description = "Local embedding endpoint key; Ollama ignores it."
  type        = string
  default     = "local-embedding-key"
}

variable "embedding_timeout_seconds" {
  description = "HTTP timeout for one embedding call."
  type        = number
  default     = 30
}

variable "embedding_cost_per_1k_tokens" {
  description = "Cost per 1,000 embedding tokens; zero for the local model."
  type        = number
  default     = 0
}

variable "otel_endpoint" {
  description = "OTLP endpoint reachable from the Lambda runtime."
  type        = string
  default     = "http://otel-collector:4317"
}

variable "enable_file_reg_event_source" {
  description = "Create the rag-file-reg -> file-service event source mapping."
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

variable "bff_client_secret" {
  description = "Keycloak rag-bff client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "pii_hydration_client_secret" {
  description = "Keycloak rag-pii-hydration client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "query_prep_client_secret" {
  description = "Keycloak rag-query-prep client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "retrieve_client_secret" {
  description = "Keycloak rag-retrieve client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "context_builder_client_secret" {
  description = "Keycloak rag-context-builder client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "answer_client_secret" {
  description = "Keycloak rag-answer client secret; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "valkey_host" {
  description = "Valkey host reachable from the MiniStack Lambda runtime."
  type        = string
  default     = "valkey"
}

variable "valkey_password" {
  description = "Valkey auth token; supplied through TF_VAR_ from local/.env.local."
  type        = string
  sensitive   = true
}

variable "embedding_model" {
  description = "Embedding model id used to embed the query."
  type        = string
  default     = "bge-m3"
}

variable "client_vpn_cidr" {
  description = "Corporate VPN CIDR allowed to reach the internal edge ALB."
  type        = string
  default     = "10.0.0.0/8"
}

variable "edge_certificate_arn" {
  description = "ACM certificate for the internal edge ALB HTTPS listener; empty locally."
  type        = string
  default     = ""
}

variable "llm_mode" {
  description = "LLM client mode; openai for Ollama locally and the approved endpoint in prod."
  type        = string
  default     = "openai"

  validation {
    condition     = contains(["test_double", "openai"], var.llm_mode)
    error_message = "llm_mode must be test_double or openai."
  }
}

variable "llm_base_url" {
  description = "OpenAI-standard chat-completions base URL reachable from the MiniStack Lambda runtime."
  type        = string
  default     = "http://host.docker.internal:11434/v1"
}

variable "llm_api_key" {
  description = "LLM API key; supplied through TF_VAR_ from the rag/<env>/llm/api-key secret."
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
  description = "Low-tier LLM model id."
  type        = string
  default     = "llama3.2:3b"
}

variable "llm_egress_cidrs" {
  description = "Approved LLM endpoint CIDRs; empty locally because the local profile has no internet egress."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.llm_egress_cidrs, "0.0.0.0/0")
    error_message = "The LLM egress allowlist must name the approved hosts, not the internet."
  }
}

variable "nli_verify_enabled" {
  description = "Load the NLI claim verifier from the classifier model store."
  type        = bool
  default     = false
}

variable "classifier_model_prefix" {
  description = "Key prefix inside the classifier model store; empty reads the bucket root."
  type        = string
  default     = ""
}

variable "rerank_url" {
  description = "TEI reranker base URL reachable from the MiniStack Lambda runtime."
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
