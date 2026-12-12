from __future__ import annotations

import pytest
from pydantic import SecretStr

from rag.commons.settings import Settings, get_settings, reset_settings_cache


def test_defaults_are_local_safe() -> None:
    settings = Settings.from_env({})

    assert settings.app_env == "local"
    assert settings.service_name == "rag"
    assert settings.log_level == "INFO"
    assert settings.aws_region == "eu-central-1"
    assert settings.aws_endpoint_url is None
    assert settings.aws_access_key_id is None
    assert settings.aws_secret_access_key is None
    assert settings.opensearch_url is None
    assert settings.otlp_endpoint is None
    assert settings.oidc_jwks_cache_seconds == 600
    assert settings.oidc_clock_skew_seconds == 60


def test_reads_local_stack_environment() -> None:
    settings = Settings.from_env(
        {
            "ENV": "local",
            "AWS_REGION": "eu-central-1",
            "AWS_ENDPOINT_URL": "http://localhost:4566",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_S3_ADDRESSING_STYLE": "path",
            "OPENSEARCH_URL": "http://localhost:9200",
            "OTEL_SERVICE_NAME": "rag-local",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317",
            "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
            "OTEL_EXPORTER_OTLP_INSECURE": "true",
            "KEYCLOAK_URL": "http://localhost:8080",
            "LOG_LEVEL": "DEBUG",
        }
    )

    assert settings.app_env == "local"
    assert settings.service_name == "rag-local"
    assert settings.log_level == "DEBUG"
    assert settings.aws_endpoint_url == "http://localhost:4566"
    assert settings.aws_access_key_id == SecretStr("test")
    assert settings.aws_secret_access_key == SecretStr("test")
    assert settings.s3_addressing_style == "path"
    assert settings.opensearch_url == "http://localhost:9200"
    assert settings.otlp_endpoint == "http://localhost:4317"
    assert settings.otlp_protocol == "grpc"
    assert settings.otlp_insecure is True
    assert settings.keycloak_url == "http://localhost:8080"


def test_retrieval_tuning_reads_the_environment() -> None:
    settings = Settings.from_env(
        {
            "RETRIEVAL_DENSE_ONLY": "true",
            "OPENSEARCH_KNN_EF_SEARCH": "64",
            "OPENSEARCH_QUERY_TIMEOUT_MS": "750",
        }
    )

    assert settings.retrieval_dense_only is True
    assert settings.opensearch_knn_ef_search == 64
    assert settings.opensearch_query_timeout_ms == 750


def test_answer_verification_reads_the_environment() -> None:
    settings = Settings.from_env(
        {
            "NLI_VERIFY_ENABLED": "true",
            "CLASSIFIER_MODEL_BUCKET": "rag-classifier-models-test",
            "CLASSIFIER_MODEL_PREFIX": "classifiers",
        }
    )

    assert settings.nli_verify_enabled is True
    assert settings.classifier_model_bucket == "rag-classifier-models-test"
    assert settings.classifier_model_prefix == "classifiers"


def test_the_default_llm_client_settings_are_local_safe() -> None:
    settings = Settings.from_env({})

    assert settings.llm_model == "qwen2.5:7b-instruct"
    assert settings.llm_low_model == "llama3.2:3b"
    assert settings.llm_base_url == "http://localhost:11434/v1"
    assert settings.llm_secret_arn == ""


def test_the_llm_key_is_not_read_from_the_environment() -> None:
    settings = Settings.from_env({"LLM_API_KEY": "should-not-be-read"})

    assert not hasattr(settings, "llm_api_key")
    assert settings.llm_secret_arn == ""


def test_rerank_tuning_reads_the_environment() -> None:
    settings = Settings.from_env(
        {
            "RERANK_PROVIDER": "tei",
            "RERANK_URL": "http://tei:8080",
            "RERANK_MODEL": "BAAI/bge-reranker-v2-m3",
            "RERANK_TIMEOUT_MS": "1500",
            "MIN_TOP_SCORE": "0.4",
            "MIN_MARGIN": "0.1",
        }
    )

    assert settings.rerank_provider == "tei"
    assert settings.rerank_url == "http://tei:8080"
    assert settings.rerank_timeout_ms == 1500
    assert settings.min_top_score == 0.4
    assert settings.min_margin == 0.1


def test_region_falls_back_to_default_region() -> None:
    settings = Settings.from_env({"AWS_DEFAULT_REGION": "eu-west-1"})

    assert settings.aws_region == "eu-west-1"


def test_explicit_region_wins_over_default_region() -> None:
    settings = Settings.from_env({"AWS_REGION": "eu-central-1", "AWS_DEFAULT_REGION": "eu-west-1"})

    assert settings.aws_region == "eu-central-1"


def test_oidc_urls_derive_from_keycloak_url() -> None:
    settings = Settings.from_env({"KEYCLOAK_URL": "http://localhost:8080", "OIDC_REALM": "rag"})

    assert settings.oidc_issuer == "http://localhost:8080/realms/rag"
    assert settings.jwks_url == ("http://localhost:8080/realms/rag/protocol/openid-connect/certs")
    assert settings.token_url == ("http://localhost:8080/realms/rag/protocol/openid-connect/token")


def test_oidc_urls_can_be_overridden() -> None:
    settings = Settings.from_env(
        {
            "OIDC_ISSUER": "https://idp.example/realms/rag",
            "OIDC_JWKS_URL": "https://internal.example/certs",
            "OIDC_TOKEN_URL": "https://internal.example/token",
            "OIDC_AUDIENCE": "rag-bff",
            "OIDC_AZP_ALLOWLIST": "rag-web, rag-console",
            "OIDC_CLIENT_ID": "rag-file-service",
            "OIDC_CLIENT_SECRET": "client-secret",
        }
    )

    assert settings.oidc_issuer == "https://idp.example/realms/rag"
    assert settings.jwks_url == "https://internal.example/certs"
    assert settings.token_url == "https://internal.example/token"
    assert settings.oidc_audience == "rag-bff"
    assert settings.oidc_azp_allowlist == frozenset({"rag-web", "rag-console"})
    assert settings.oidc_client_id == "rag-file-service"
    assert settings.oidc_client_secret == SecretStr("client-secret")


def test_clock_skew_is_configurable_and_capped_at_sixty_seconds() -> None:
    within = Settings.from_env({"OIDC_CLOCK_SKEW_SECONDS": "15"})
    over = Settings.from_env({"OIDC_CLOCK_SKEW_SECONDS": "600"})
    negative = Settings.from_env({"OIDC_CLOCK_SKEW_SECONDS": "-5"})

    assert within.oidc_clock_skew_seconds == 15
    assert over.oidc_clock_skew_seconds == 60
    assert negative.oidc_clock_skew_seconds == 0


def test_secrets_are_not_rendered() -> None:
    settings = Settings.from_env(
        {
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "super-secret-value",
        }
    )

    rendered = repr(settings)
    assert "super-secret-value" not in rendered
    assert settings.aws_secret_access_key is not None
    assert settings.aws_secret_access_key.get_secret_value() == "super-secret-value"


def test_unknown_environment_variables_are_ignored() -> None:
    settings = Settings.from_env({"UNRELATED_SETTING": "ignored"})

    assert settings.app_env == "local"


def test_settings_are_frozen() -> None:
    settings = Settings.from_env({})

    with pytest.raises(Exception):  # noqa: B017 - pydantic raises ValidationError
        settings.aws_region = "us-east-1"  # type: ignore[misc]


def test_file_service_settings_read_env_and_are_capped() -> None:
    settings = Settings.from_env(
        {
            "KEYCLOAK_ADMIN": "admin",
            "KEYCLOAK_ADMIN_PASSWORD": "admin-secret",
            "ENTITLEMENT_CACHE_SECONDS": "600",
            "DOCUMENTS_TABLE": "rag-documents-local",
            "RAW_DOCS_BUCKET": "rag-raw-docs-local",
            "AUDIT_BUCKET": "rag-audit-local",
            "FILE_INDEX_NAME": "rag-files",
            "UPLOAD_URL_TTL_SECONDS": "3600",
            "MAX_UPLOAD_BYTES": "999999999",
            "CORS_ALLOW_ORIGIN": "http://localhost:5173",
        }
    )

    assert settings.keycloak_admin == "admin"
    assert settings.keycloak_admin_password == SecretStr("admin-secret")
    assert settings.entitlement_cache_seconds == 60
    assert settings.documents_table == "rag-documents-local"
    assert settings.raw_docs_bucket == "rag-raw-docs-local"
    assert settings.audit_bucket == "rag-audit-local"
    assert settings.file_index_name == "rag-files"
    assert settings.upload_url_ttl_seconds == 900
    assert settings.max_upload_bytes == 52_428_800
    assert settings.cors_allow_origin == "http://localhost:5173"


def test_orchestrator_settings_read_env_and_cap_the_ttl() -> None:
    settings = Settings.from_env(
        {
            "TEMP_META_TABLE": "rag-temp-meta-local",
            "TEMP_CHUNKS_BUCKET": "rag-temp-chunks-local",
            "QUARANTINE_BUCKET": "rag-quarantine-local",
            "PDF_QUEUE_URL": "http://localhost:4566/000000000000/rag-pdf.fifo",
            "PII_QUEUE_URL": "http://localhost:4566/000000000000/rag-pii.fifo",
            "TEMP_REG_QUEUE_URL": "http://localhost:4566/000000000000/rag-temp-reg.fifo",
            "TEMP_META_TTL_DAYS": "90",
        }
    )

    assert settings.temp_meta_table == "rag-temp-meta-local"
    assert settings.temp_chunks_bucket == "rag-temp-chunks-local"
    assert settings.quarantine_bucket == "rag-quarantine-local"
    assert settings.pdf_queue_url.endswith("rag-pdf.fifo")
    assert settings.pii_queue_url.endswith("rag-pii.fifo")
    assert settings.temp_reg_queue_url.endswith("rag-temp-reg.fifo")
    assert settings.temp_meta_ttl_days == 30


def test_registration_settings_read_the_orchestrator_queue_url() -> None:
    settings = Settings.from_env(
        {"ORCHESTRATOR_QUEUE_URL": "http://localhost:4566/000000000000/rag-orchestrator.fifo"}
    )

    assert settings.orchestrator_queue_url.endswith("rag-orchestrator.fifo")


def test_the_processed_bucket_is_read_only_from_its_environment_variable() -> None:
    derived = Settings.from_env(
        {
            "APP_ENV": "local",
            "RAW_DOCS_BUCKET": "rag-raw-docs-local",
            "PROCESSED_BUCKET": "custom-processed",
        }
    )
    default = Settings.from_env({"APP_ENV": "local", "RAW_DOCS_BUCKET": "rag-raw-docs-local"})

    assert derived.processed_bucket == "custom-processed"
    assert default.processed_bucket == "rag-processed"


def test_promotion_settings_read_the_processed_store_and_event_bus() -> None:
    settings = Settings.from_env(
        {
            "PROCESSED_BUCKET": "rag-processed-local",
            "PROCESSED_EVENT_BUS": "rag-events",
        }
    )

    assert settings.processed_bucket == "rag-processed-local"
    assert settings.processed_event_bus == "rag-events"


def test_ner_settings_are_read_and_the_timeout_is_capped() -> None:
    settings = Settings.from_env(
        {
            "NER_URL": "http://ner-service:8000",
            "NER_TIMEOUT_SECONDS": "999",
        }
    )

    assert settings.ner_url == "http://ner-service:8000"
    assert settings.ner_timeout_seconds == 60.0


def test_pii_registry_settings_are_read() -> None:
    settings = Settings.from_env(
        {
            "PII_MAP_TABLE": "rag-pii-map-local",
            "PII_KEY_ALIAS": "alias/rag-pii-map-local",
        }
    )

    assert settings.pii_map_table == "rag-pii-map-local"
    assert settings.pii_key_alias == "alias/rag-pii-map-local"


def test_bff_intake_settings_are_read_and_have_local_defaults() -> None:  # noqa: PLR0915
    defaults = Settings.from_env({})
    assert defaults.questions_table == "rag-questions"
    assert defaults.quota_table == "rag-quota"
    assert defaults.feedback_table == "rag-feedback"
    assert defaults.pii_hydration_audience == "rag-pii-hydration"
    assert defaults.question_stream_path == "/stream"
    assert defaults.question_record_ttl_seconds == 86_400
    assert defaults.quota_user_capacity == 50_000
    assert defaults.quota_user_refill_per_second == 2.3
    assert defaults.quota_tenant_capacity == 2_000_000
    assert defaults.quota_tenant_refill_per_second == 60.0
    assert defaults.quota_reserve_tokens == 1_000
    assert defaults.query_prep_queue_url == ""
    assert defaults.query_prep_audience == "rag-query-prep"
    assert defaults.retrieve_queue_url == ""
    assert defaults.retrieve_audience == "rag-retrieve"
    assert defaults.query_prep_tier_threshold == 0.6
    assert defaults.retrieve_top_n == 5
    assert defaults.entity_boost == 0.01
    assert defaults.context_builder_queue_url == ""
    assert defaults.context_builder_audience == "rag-context-builder"
    assert defaults.answer_queue_url == ""
    assert defaults.answer_audience == "rag-answer"
    assert defaults.prompt_budget_tokens == 6_000
    assert defaults.private_tenant is False
    assert defaults.llm_secret_arn == ""
    assert defaults.llm_base_url == "http://localhost:11434/v1"
    assert defaults.llm_model == "qwen2.5:7b-instruct"
    assert defaults.llm_low_model == "llama3.2:3b"
    assert defaults.llm_timeout_seconds == 30.0
    assert defaults.llm_cost_in_per_1k == 0.0
    assert defaults.llm_cost_out_per_1k == 0.0
    assert defaults.answer_prompt_version == "answer-v1"
    assert defaults.valkey_url == "redis://localhost:6379/0"
    assert defaults.answer_stream_maxlen == 2_000
    assert defaults.answer_stream_ttl_seconds == 3_600
    assert defaults.cancel_ttl_seconds == 3_600
    assert defaults.edge_audience == "rag-edge"
    assert defaults.edge_idle_timeout_seconds == 30
    assert defaults.edge_keepalive_seconds == 10
    assert defaults.stream_read_block_ms == 15_000

    settings = Settings.from_env(
        {
            "QUESTIONS_TABLE": "rag-questions-local",
            "QUOTA_TABLE": "rag-quota-local",
            "FEEDBACK_TABLE": "rag-feedback-local",
            "PII_HYDRATION_QUEUE_URL": (
                "http://localhost:4566/000000000000/rag-pii-hydration.fifo"
            ),
            "PII_HYDRATION_AUDIENCE": "rag-pii-hydration-local",
            "QUESTION_STREAM_PATH": "/answers",
            "QUESTION_RECORD_TTL_SECONDS": "3600",
            "QUOTA_USER_CAPACITY": "10000",
            "QUOTA_USER_REFILL_PER_SECOND": "1.5",
            "QUOTA_TENANT_CAPACITY": "100000",
            "QUOTA_TENANT_REFILL_PER_SECOND": "30",
            "QUOTA_RESERVE_TOKENS": "500",
            "QUERY_PREP_QUEUE_URL": ("http://localhost:4566/000000000000/rag-query-prep.fifo"),
            "QUERY_PREP_AUDIENCE": "rag-query-prep-local",
            "RETRIEVE_QUEUE_URL": ("http://localhost:4566/000000000000/rag-retrieve.fifo"),
            "RETRIEVE_AUDIENCE": "rag-retrieve-local",
            "QUERY_PREP_TIER_THRESHOLD": "0.8",
            "RETRIEVE_TOP_N": "7",
            "ENTITY_BOOST": "0.05",
            "CONTEXT_BUILDER_QUEUE_URL": (
                "http://localhost:4566/000000000000/rag-context-builder.fifo"
            ),
            "CONTEXT_BUILDER_AUDIENCE": "rag-context-builder-local",
            "ANSWER_QUEUE_URL": ("http://localhost:4566/000000000000/rag-answer.fifo"),
            "ANSWER_AUDIENCE": "rag-answer-local",
            "PROMPT_BUDGET_TOKENS": "5000",
            "PRIVATE_TENANT": "true",
            "LLM_BASE_URL": "http://ollama:11434/v1",
            "LLM_SECRET_ARN": "arn:aws:secretsmanager:eu-central-1:1:secret:llm",
            "LLM_MODEL": "qwen2.5:7b-instruct",
            "LLM_TIMEOUT_SECONDS": "45",
            "LLM_COST_IN_PER_1K": "0.001",
            "LLM_COST_OUT_PER_1K": "0.002",
            "ANSWER_PROMPT_VERSION": "answer-v2",
            "VALKEY_URL": "redis://valkey:6379/1",
            "ANSWER_STREAM_MAXLEN": "1000",
            "ANSWER_STREAM_TTL_SECONDS": "1800",
            "CANCEL_TTL_SECONDS": "900",
            "EDGE_AUDIENCE": "rag-edge-local",
            "EDGE_IDLE_TIMEOUT_SECONDS": "20",
            "EDGE_KEEPALIVE_SECONDS": "5",
            "STREAM_READ_BLOCK_MS": "8000",
        }
    )

    assert settings.questions_table == "rag-questions-local"
    assert settings.quota_table == "rag-quota-local"
    assert settings.feedback_table == "rag-feedback-local"
    assert settings.pii_hydration_queue_url.endswith("rag-pii-hydration.fifo")
    assert settings.pii_hydration_audience == "rag-pii-hydration-local"
    assert settings.question_stream_path == "/answers"
    assert settings.question_record_ttl_seconds == 3600
    assert settings.quota_user_capacity == 10_000
    assert settings.quota_user_refill_per_second == 1.5
    assert settings.quota_tenant_capacity == 100_000
    assert settings.quota_tenant_refill_per_second == 30.0
    assert settings.quota_reserve_tokens == 500
    assert settings.query_prep_queue_url.endswith("rag-query-prep.fifo")
    assert settings.query_prep_audience == "rag-query-prep-local"
    assert settings.retrieve_queue_url.endswith("rag-retrieve.fifo")
    assert settings.retrieve_audience == "rag-retrieve-local"
    assert settings.query_prep_tier_threshold == 0.8
    assert settings.retrieve_top_n == 7
    assert settings.entity_boost == 0.05
    assert settings.context_builder_queue_url.endswith("rag-context-builder.fifo")
    assert settings.context_builder_audience == "rag-context-builder-local"
    assert settings.answer_queue_url.endswith("rag-answer.fifo")
    assert settings.answer_audience == "rag-answer-local"
    assert settings.prompt_budget_tokens == 5_000
    assert settings.private_tenant is True
    assert settings.llm_base_url == "http://ollama:11434/v1"
    assert settings.llm_secret_arn == "arn:aws:secretsmanager:eu-central-1:1:secret:llm"
    assert settings.llm_model == "qwen2.5:7b-instruct"
    assert settings.llm_timeout_seconds == 45.0
    assert settings.llm_cost_in_per_1k == 0.001
    assert settings.llm_cost_out_per_1k == 0.002
    assert settings.answer_prompt_version == "answer-v2"
    assert settings.valkey_url == "redis://valkey:6379/1"
    assert settings.answer_stream_maxlen == 1_000
    assert settings.answer_stream_ttl_seconds == 1_800
    assert settings.cancel_ttl_seconds == 900
    assert settings.edge_audience == "rag-edge-local"
    assert settings.edge_idle_timeout_seconds == 20
    assert settings.edge_keepalive_seconds == 5
    assert settings.stream_read_block_ms == 8_000


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_settings_cache()
    monkeypatch.setenv("OTEL_SERVICE_NAME", "worker-a")

    first = get_settings()
    monkeypatch.setenv("OTEL_SERVICE_NAME", "worker-b")
    second = get_settings()

    assert first is second
    assert first.service_name == "worker-a"

    reset_settings_cache()
    third = get_settings()
    assert third.service_name == "worker-b"
    reset_settings_cache()
