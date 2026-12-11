env            = "local"
region         = "eu-central-1"
use_localstack = true

state_bucket                = "rag-tfstate-local"
kms_deletion_window_in_days = 7
log_retention_days          = 7
access_log_retention_days   = 7
worm_retention_days         = 1
# The emulator has no endpoint ids, so the SourceVpce deny is enabled only on AWS.
enforce_vpce = false

cors_allow_origin = "http://localhost:5173"

# Local compose service names; the Lambda runs inside the MiniStack container on
# the same compose network.
opensearch_url               = "http://opensearch:9200"
otel_endpoint                = "http://otel-collector:4317"
enable_file_reg_event_source = true

# MiniStack runs the worker in its container, so host Ollama is reached through
# the Docker host gateway; the model id is selected per environment in the module.
embedding_base_url           = "http://host.docker.internal:11434/v1"
embedding_api_key            = "local-embedding-key"
embedding_timeout_seconds    = 30
embedding_cost_per_1k_tokens = 0

# Compose-internal NER service; MiniStack Lambda runs on the same network.
ner_url             = "http://ner-service:8000"
ner_timeout_seconds = 10

# Secret containers only; values are set out of band (locally from .env.local).
secrets = {
  "oidc/rag-bff"             = "Keycloak confidential client secret for rag-bff"
  "oidc/rag-file-service"    = "Keycloak confidential client secret for rag-file-service"
  "oidc/rag-ingest"          = "Keycloak confidential client secret for rag-ingest"
  "oidc/rag-eval"            = "Keycloak confidential client secret for rag-eval"
  "oidc/rag-pii-hydration"   = "Keycloak confidential client secret for rag-pii-hydration"
  "oidc/rag-query-prep"      = "Keycloak confidential client secret for rag-query-prep"
  "oidc/rag-retrieve"        = "Keycloak confidential client secret for rag-retrieve"
  "oidc/rag-context-builder" = "Keycloak confidential client secret for rag-context-builder"
  "oidc/rag-answer"          = "Keycloak confidential client secret for rag-answer"
  "llm/api-key"              = "Approved LLM API key (DeepSeek); set out of band"
}

# The local profile calls host Ollama through the Docker host gateway and has no
# internet egress; the deployed profile points the same client at DeepSeek.
llm_mode         = "openai"
llm_base_url     = "http://host.docker.internal:11434/v1"
llm_model        = "llama3.2:3b"
llm_low_model    = "llama3.2:3b"
llm_egress_cidrs = []

nli_verify_enabled      = false
classifier_model_prefix = ""

# Local TEI reranker; the MiniStack Lambda reaches the compose service by name.
rerank_url               = "http://rerank:8080"
rerank_timeout_ms        = 2000
rerank_bedrock_model_arn = ""

opensearch_knn_ef_search    = 100
opensearch_query_timeout_ms = 500
