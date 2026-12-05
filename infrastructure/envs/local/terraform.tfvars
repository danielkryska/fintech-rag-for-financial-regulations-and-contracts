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

# Compose-internal NER service; MiniStack Lambda runs on the same network.
ner_url             = "http://ner-service:8000"
ner_timeout_seconds = 10

# Secret containers only; values are set out of band (locally from .env.local).
secrets = {
  "oidc/rag-bff"          = "Keycloak confidential client secret for rag-bff"
  "oidc/rag-file-service" = "Keycloak confidential client secret for rag-file-service"
  "oidc/rag-ingest"       = "Keycloak confidential client secret for rag-ingest"
  "oidc/rag-eval"         = "Keycloak confidential client secret for rag-eval"
}
