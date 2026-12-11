"""Typed settings for every worker.

Workers read configuration from the process environment. The local stack writes
``local/.env.local`` with the same names (see ``local/.env.example``); deployed
tasks receive them from the task definition or Secrets Manager.

No network or AWS call happens here: constructing ``Settings`` only parses
strings. Secrets are held as :class:`pydantic.SecretStr` and never rendered.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

DEFAULT_KEYCLOAK_URL = "http://localhost:8080"
DEFAULT_OIDC_REALM = "rag"
MAX_CLOCK_SKEW_SECONDS = 60
MAX_ENTITLEMENT_CACHE_SECONDS = 60
MAX_UPLOAD_URL_TTL_SECONDS = 900
MAX_UPLOAD_BYTES = 52_428_800
DEFAULT_TEMP_META_TTL_DAYS = 7
MAX_TEMP_META_TTL_DAYS = 30
DEFAULT_NER_TIMEOUT_SECONDS = 10.0
MAX_NER_TIMEOUT_SECONDS = 60.0
DEFAULT_EMBEDDING_TIMEOUT_SECONDS = 30.0
MAX_EMBEDDING_TIMEOUT_SECONDS = 120.0
DEFAULT_EMBEDDING_BASE_URL = "http://localhost:11434/v1"
DEFAULT_OPENSEARCH_TIMEOUT_SECONDS = 10.0
MAX_OPENSEARCH_TIMEOUT_SECONDS = 120.0
DEFAULT_KNN_EF_SEARCH = 100
MAX_KNN_EF_SEARCH = 10_000
DEFAULT_OPENSEARCH_QUERY_TIMEOUT_MS = 500
MAX_OPENSEARCH_QUERY_TIMEOUT_MS = 60_000
DEFAULT_QUESTION_RECORD_TTL_SECONDS = 86_400
DEFAULT_QUESTION_STREAM_PATH = "/stream"
DEFAULT_PII_HYDRATION_AUDIENCE = "rag-pii-hydration"
DEFAULT_QUOTA_USER_CAPACITY = 50_000
DEFAULT_QUOTA_USER_REFILL_PER_SECOND = 2.3
DEFAULT_QUOTA_TENANT_CAPACITY = 2_000_000
DEFAULT_QUOTA_TENANT_REFILL_PER_SECOND = 60.0
DEFAULT_QUOTA_RESERVE_TOKENS = 1_000
DEFAULT_QUERY_PREP_AUDIENCE = "rag-query-prep"
DEFAULT_RETRIEVE_AUDIENCE = "rag-retrieve"
DEFAULT_TIER_THRESHOLD = 0.6
DEFAULT_GLOSSARY_TABLE = "rag-glossary"
DEFAULT_GLOSSARY_VERSION = 1
DEFAULT_GLOSSARY_CACHE_SECONDS = 300
DEFAULT_CONTEXT_BUILDER_AUDIENCE = "rag-context-builder"
DEFAULT_RETRIEVE_TOP_N = 5
DEFAULT_ENTITY_BOOST = 0.01
DEFAULT_ANSWER_AUDIENCE = "rag-answer"
DEFAULT_PROMPT_BUDGET_TOKENS = 6_000
DEFAULT_LLM_MODE: Literal["test_double", "openai"] = "openai"
DEFAULT_LLM_BASE_URL = "http://localhost:11434/v1"
DEFAULT_LLM_MODEL = "llama3.2:3b"
DEFAULT_LLM_LOW_MODEL = "llama3.2:3b"
DEFAULT_MIN_TOP_SCORE = 0.30
DEFAULT_MIN_MARGIN = 0.05
DEFAULT_RERANK_PROVIDER: Literal["none", "tei", "bedrock"] = "none"
DEFAULT_RERANK_MODEL = "BAAI/bge-reranker-v2-m3"
DEFAULT_RERANK_TIMEOUT_MS = 2000
MAX_RERANK_TIMEOUT_MS = 30_000
DEFAULT_LLM_TIMEOUT_SECONDS = 30.0
MAX_LLM_TIMEOUT_SECONDS = 300.0
DEFAULT_ANSWER_PROMPT_VERSION = "answer-v1"
DEFAULT_VALKEY_URL = "redis://localhost:6379/0"
DEFAULT_ANSWER_STREAM_MAXLEN = 2_000
DEFAULT_ANSWER_STREAM_TTL_SECONDS = 3_600
DEFAULT_CANCEL_TTL_SECONDS = 3_600
DEFAULT_EDGE_AUDIENCE = "rag-edge"
DEFAULT_EDGE_IDLE_TIMEOUT_SECONDS = 30
DEFAULT_EDGE_KEEPALIVE_SECONDS = 10
DEFAULT_STREAM_READ_BLOCK_MS = 15_000


def _env(
    environ: Mapping[str, str],
    *names: str,
) -> str | None:
    for name in names:
        value = environ.get(name)
        if value is not None and value != "":
            return value
    return None


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    app_env: str = "local"
    service_name: str = "rag"
    log_level: str = "INFO"

    aws_region: str = "eu-central-1"
    aws_endpoint_url: str | None = None
    aws_access_key_id: SecretStr | None = None
    aws_secret_access_key: SecretStr | None = None
    s3_addressing_style: Literal["auto", "virtual", "path"] = "auto"
    opensearch_url: str | None = None

    keycloak_url: str = DEFAULT_KEYCLOAK_URL
    oidc_realm: str = DEFAULT_OIDC_REALM
    oidc_issuer: str = f"{DEFAULT_KEYCLOAK_URL}/realms/{DEFAULT_OIDC_REALM}"
    oidc_jwks_url: str | None = None
    oidc_token_url: str | None = None
    oidc_audience: str | None = None
    oidc_azp_allowlist: frozenset[str] = frozenset()
    oidc_jwks_cache_seconds: int = 600
    oidc_clock_skew_seconds: int = MAX_CLOCK_SKEW_SECONDS
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None

    keycloak_admin: str | None = None
    keycloak_admin_password: SecretStr | None = None
    entitlement_cache_seconds: int = MAX_ENTITLEMENT_CACHE_SECONDS

    cors_allow_origin: str = "http://localhost:5173"
    documents_table: str = "rag-documents"
    raw_docs_bucket: str = "rag-raw-docs"
    audit_bucket: str = "rag-audit"
    file_index_name: str = "rag-files"
    upload_url_ttl_seconds: int = MAX_UPLOAD_URL_TTL_SECONDS
    max_upload_bytes: int = MAX_UPLOAD_BYTES

    questions_table: str = "rag-questions"
    quota_table: str = "rag-quota"
    feedback_table: str = "rag-feedback"
    pii_hydration_queue_url: str = ""
    pii_hydration_audience: str = DEFAULT_PII_HYDRATION_AUDIENCE
    question_stream_path: str = DEFAULT_QUESTION_STREAM_PATH
    question_record_ttl_seconds: int = Field(
        default=DEFAULT_QUESTION_RECORD_TTL_SECONDS,
        ge=1,
    )
    quota_user_capacity: int = Field(default=DEFAULT_QUOTA_USER_CAPACITY, ge=1)
    quota_user_refill_per_second: float = Field(
        default=DEFAULT_QUOTA_USER_REFILL_PER_SECOND,
        ge=0.0,
    )
    quota_tenant_capacity: int = Field(default=DEFAULT_QUOTA_TENANT_CAPACITY, ge=1)
    quota_tenant_refill_per_second: float = Field(
        default=DEFAULT_QUOTA_TENANT_REFILL_PER_SECOND,
        ge=0.0,
    )
    quota_reserve_tokens: int = Field(default=DEFAULT_QUOTA_RESERVE_TOKENS, ge=1)

    query_prep_queue_url: str = ""
    query_prep_audience: str = DEFAULT_QUERY_PREP_AUDIENCE
    retrieve_queue_url: str = ""
    retrieve_audience: str = DEFAULT_RETRIEVE_AUDIENCE
    query_prep_tier_threshold: float = Field(default=DEFAULT_TIER_THRESHOLD, ge=0.0, le=1.0)
    glossary_table: str = DEFAULT_GLOSSARY_TABLE
    glossary_version: int = Field(default=DEFAULT_GLOSSARY_VERSION, ge=1)
    glossary_cache_seconds: int = Field(default=DEFAULT_GLOSSARY_CACHE_SECONDS, ge=1)
    retrieve_top_n: int = Field(default=DEFAULT_RETRIEVE_TOP_N, ge=1, le=20)
    entity_boost: float = Field(default=DEFAULT_ENTITY_BOOST, ge=0.0)
    context_builder_queue_url: str = ""
    context_builder_audience: str = DEFAULT_CONTEXT_BUILDER_AUDIENCE
    answer_queue_url: str = ""
    answer_audience: str = DEFAULT_ANSWER_AUDIENCE
    prompt_budget_tokens: int = Field(default=DEFAULT_PROMPT_BUDGET_TOKENS, ge=1)
    private_tenant: bool = False

    llm_mode: Literal["test_double", "openai"] = DEFAULT_LLM_MODE
    llm_base_url: str = DEFAULT_LLM_BASE_URL
    llm_api_key: SecretStr | None = None
    llm_model: str = Field(default=DEFAULT_LLM_MODEL, min_length=1, max_length=128)
    llm_low_model: str = Field(default=DEFAULT_LLM_LOW_MODEL, min_length=1, max_length=128)
    min_top_score: float = Field(default=DEFAULT_MIN_TOP_SCORE, ge=0.0, le=1.0)
    min_margin: float = Field(default=DEFAULT_MIN_MARGIN, ge=0.0, le=1.0)
    rerank_provider: Literal["none", "tei", "bedrock"] = DEFAULT_RERANK_PROVIDER
    rerank_url: str = ""
    rerank_model: str = Field(default=DEFAULT_RERANK_MODEL, min_length=1, max_length=128)
    rerank_bedrock_model_arn: str = ""
    rerank_timeout_ms: int = Field(
        default=DEFAULT_RERANK_TIMEOUT_MS,
        ge=1,
        le=MAX_RERANK_TIMEOUT_MS,
    )
    llm_timeout_seconds: float = Field(
        default=DEFAULT_LLM_TIMEOUT_SECONDS,
        ge=0.1,
        le=MAX_LLM_TIMEOUT_SECONDS,
    )
    llm_cost_in_per_1k: float = Field(default=0.0, ge=0.0)
    llm_cost_out_per_1k: float = Field(default=0.0, ge=0.0)
    answer_prompt_version: str = Field(
        default=DEFAULT_ANSWER_PROMPT_VERSION,
        min_length=1,
        max_length=64,
    )
    nli_verify_enabled: bool = False
    classifier_model_bucket: str = "rag-classifier-models"
    classifier_model_prefix: str = ""

    valkey_url: str = DEFAULT_VALKEY_URL
    answer_stream_maxlen: int = Field(default=DEFAULT_ANSWER_STREAM_MAXLEN, ge=1)
    answer_stream_ttl_seconds: int = Field(default=DEFAULT_ANSWER_STREAM_TTL_SECONDS, ge=1)
    cancel_ttl_seconds: int = Field(default=DEFAULT_CANCEL_TTL_SECONDS, ge=1)

    edge_audience: str = DEFAULT_EDGE_AUDIENCE
    edge_idle_timeout_seconds: int = Field(default=DEFAULT_EDGE_IDLE_TIMEOUT_SECONDS, ge=1)
    edge_keepalive_seconds: int = Field(default=DEFAULT_EDGE_KEEPALIVE_SECONDS, ge=1)
    stream_read_block_ms: int = Field(default=DEFAULT_STREAM_READ_BLOCK_MS, ge=1)

    temp_meta_table: str = "rag-temp-meta"
    temp_chunks_bucket: str = "rag-temp-chunks"
    processed_bucket: str = "rag-processed"
    quarantine_bucket: str = "rag-quarantine"
    pdf_queue_url: str = ""
    pii_queue_url: str = ""
    temp_reg_queue_url: str = ""
    orchestrator_queue_url: str = ""
    temp_meta_ttl_days: int = DEFAULT_TEMP_META_TTL_DAYS
    pii_map_table: str = "rag-pii-map"
    pii_key_alias: str = "alias/rag-pii-map"
    ner_url: str = ""
    ner_timeout_seconds: float = DEFAULT_NER_TIMEOUT_SECONDS
    processed_event_bus: str = ""
    embedding_queue_url: str = ""
    embedding_model: str = Field(
        default="amazon.titan-embed-text-v2:0",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )
    embedding_base_url: str = DEFAULT_EMBEDDING_BASE_URL
    embedding_api_key: SecretStr | None = None
    embedding_timeout_seconds: float = DEFAULT_EMBEDDING_TIMEOUT_SECONDS
    embedding_cost_per_1k_tokens: float = Field(default=0.0, ge=0.0)
    chunks_table: str = "rag-chunks"
    index_writer_queue_url: str = ""
    chunks_index_alias: str = "rag-chunks"
    chunks_index_write_alias: str = "rag-chunks-write"
    chunks_index_version: int = Field(default=1, ge=1)
    index_template_path: str = ""
    index_number_of_replicas: int | None = Field(default=None, ge=0)
    index_old_version_retention_days: int = Field(default=7, ge=1)
    opensearch_timeout_seconds: float = DEFAULT_OPENSEARCH_TIMEOUT_SECONDS
    opensearch_knn_ef_search: int = Field(
        default=DEFAULT_KNN_EF_SEARCH,
        ge=1,
        le=MAX_KNN_EF_SEARCH,
    )
    opensearch_query_timeout_ms: int = Field(
        default=DEFAULT_OPENSEARCH_QUERY_TIMEOUT_MS,
        ge=1,
        le=MAX_OPENSEARCH_QUERY_TIMEOUT_MS,
    )
    retrieval_dense_only: bool = False

    otlp_endpoint: str | None = None
    otlp_protocol: Literal["grpc", "http"] = "grpc"
    otlp_insecure: bool = True
    traces_enabled: bool = True
    metrics_enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def _derive_issuer(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data
        if data.get("oidc_issuer"):
            return data
        keycloak_url = str(data.get("keycloak_url") or DEFAULT_KEYCLOAK_URL)
        realm = str(data.get("oidc_realm") or DEFAULT_OIDC_REALM)
        return {**data, "oidc_issuer": f"{keycloak_url.rstrip('/')}/realms/{realm}"}

    @model_validator(mode="before")
    @classmethod
    def _derive_embedding_model(cls, data: Any) -> Any:
        if not isinstance(data, Mapping) or data.get("embedding_model"):
            return data
        local = str(data.get("app_env") or "local") == "local"
        model = "bge-m3" if local else "amazon.titan-embed-text-v2:0"
        return {**data, "embedding_model": model}

    @field_validator("oidc_azp_allowlist", mode="before")
    @classmethod
    def _parse_azp_allowlist(cls, value: Any) -> Any:
        if value is None:
            return frozenset()
        if isinstance(value, str):
            return frozenset(item.strip() for item in value.split(",") if item.strip())
        if isinstance(value, (set, frozenset, list, tuple)):
            return frozenset(str(item) for item in value)
        return value

    @field_validator("oidc_clock_skew_seconds")
    @classmethod
    def _cap_clock_skew(cls, value: int) -> int:
        return min(max(value, 0), MAX_CLOCK_SKEW_SECONDS)

    @field_validator("entitlement_cache_seconds")
    @classmethod
    def _cap_entitlement_cache(cls, value: int) -> int:
        return min(max(value, 0), MAX_ENTITLEMENT_CACHE_SECONDS)

    @field_validator("upload_url_ttl_seconds")
    @classmethod
    def _cap_upload_url_ttl(cls, value: int) -> int:
        return min(max(value, 1), MAX_UPLOAD_URL_TTL_SECONDS)

    @field_validator("max_upload_bytes")
    @classmethod
    def _cap_max_upload_bytes(cls, value: int) -> int:
        return min(max(value, 1), MAX_UPLOAD_BYTES)

    @field_validator("temp_meta_ttl_days")
    @classmethod
    def _cap_temp_meta_ttl(cls, value: int) -> int:
        return min(max(value, 1), MAX_TEMP_META_TTL_DAYS)

    @field_validator("ner_timeout_seconds")
    @classmethod
    def _cap_ner_timeout(cls, value: float) -> float:
        return min(max(value, 0.1), MAX_NER_TIMEOUT_SECONDS)

    @field_validator("embedding_timeout_seconds")
    @classmethod
    def _cap_embedding_timeout(cls, value: float) -> float:
        return min(max(value, 0.1), MAX_EMBEDDING_TIMEOUT_SECONDS)

    @field_validator("opensearch_timeout_seconds")
    @classmethod
    def _cap_opensearch_timeout(cls, value: float) -> float:
        return min(max(value, 0.1), MAX_OPENSEARCH_TIMEOUT_SECONDS)

    @field_validator("otlp_protocol", mode="before")
    @classmethod
    def _normalise_protocol(cls, value: Any) -> Any:
        if isinstance(value, str):
            normalised = value.strip().lower()
            if normalised.startswith("http"):
                return "http"
            if normalised.startswith("grpc"):
                return "grpc"
        return value

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or (
            f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/certs"
        )

    @property
    def token_url(self) -> str:
        return self.oidc_token_url or (
            f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/token"
        )

    @property
    def resolved_index_replicas(self) -> int:
        if self.index_number_of_replicas is not None:
            return self.index_number_of_replicas
        return 2 if self.app_env == "prod" else 0

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:  # noqa: PLR0915
        source = os.environ if environ is None else environ
        values: dict[str, Any] = {}

        def put(field: str, *names: str) -> None:
            value = _env(source, *names)
            if value is not None:
                values[field] = value

        put("app_env", "APP_ENV", "ENV")
        put("service_name", "OTEL_SERVICE_NAME")
        put("log_level", "LOG_LEVEL")
        put("aws_region", "AWS_REGION", "AWS_DEFAULT_REGION")
        put("aws_endpoint_url", "AWS_ENDPOINT_URL")
        put("aws_access_key_id", "AWS_ACCESS_KEY_ID")
        put("aws_secret_access_key", "AWS_SECRET_ACCESS_KEY")
        put("s3_addressing_style", "AWS_S3_ADDRESSING_STYLE")
        put("opensearch_url", "OPENSEARCH_URL")
        put("keycloak_url", "KEYCLOAK_URL")
        put("oidc_realm", "OIDC_REALM")
        put("oidc_issuer", "OIDC_ISSUER")
        put("oidc_jwks_url", "OIDC_JWKS_URL")
        put("oidc_token_url", "OIDC_TOKEN_URL")
        put("oidc_audience", "OIDC_AUDIENCE")
        put("oidc_azp_allowlist", "OIDC_AZP_ALLOWLIST")
        put("oidc_jwks_cache_seconds", "OIDC_JWKS_CACHE_SECONDS")
        put("oidc_clock_skew_seconds", "OIDC_CLOCK_SKEW_SECONDS")
        put("oidc_client_id", "OIDC_CLIENT_ID")
        put("oidc_client_secret", "OIDC_CLIENT_SECRET")
        put("keycloak_admin", "KEYCLOAK_ADMIN")
        put("keycloak_admin_password", "KEYCLOAK_ADMIN_PASSWORD")
        put("entitlement_cache_seconds", "ENTITLEMENT_CACHE_SECONDS")
        put("cors_allow_origin", "CORS_ALLOW_ORIGIN")
        put("documents_table", "DOCUMENTS_TABLE")
        put("raw_docs_bucket", "RAW_DOCS_BUCKET")
        put("audit_bucket", "AUDIT_BUCKET")
        put("file_index_name", "FILE_INDEX_NAME")
        put("upload_url_ttl_seconds", "UPLOAD_URL_TTL_SECONDS")
        put("max_upload_bytes", "MAX_UPLOAD_BYTES")
        put("questions_table", "QUESTIONS_TABLE")
        put("quota_table", "QUOTA_TABLE")
        put("feedback_table", "FEEDBACK_TABLE")
        put("pii_hydration_queue_url", "PII_HYDRATION_QUEUE_URL")
        put("pii_hydration_audience", "PII_HYDRATION_AUDIENCE")
        put("question_stream_path", "QUESTION_STREAM_PATH")
        put("question_record_ttl_seconds", "QUESTION_RECORD_TTL_SECONDS")
        put("quota_user_capacity", "QUOTA_USER_CAPACITY")
        put("quota_user_refill_per_second", "QUOTA_USER_REFILL_PER_SECOND")
        put("quota_tenant_capacity", "QUOTA_TENANT_CAPACITY")
        put("quota_tenant_refill_per_second", "QUOTA_TENANT_REFILL_PER_SECOND")
        put("quota_reserve_tokens", "QUOTA_RESERVE_TOKENS")
        put("query_prep_queue_url", "QUERY_PREP_QUEUE_URL")
        put("query_prep_audience", "QUERY_PREP_AUDIENCE")
        put("retrieve_queue_url", "RETRIEVE_QUEUE_URL")
        put("retrieve_audience", "RETRIEVE_AUDIENCE")
        put("query_prep_tier_threshold", "QUERY_PREP_TIER_THRESHOLD")
        put("glossary_table", "GLOSSARY_TABLE")
        put("glossary_version", "GLOSSARY_VERSION")
        put("glossary_cache_seconds", "GLOSSARY_CACHE_SECONDS")
        put("retrieve_top_n", "RETRIEVE_TOP_N")
        put("entity_boost", "ENTITY_BOOST")
        put("context_builder_queue_url", "CONTEXT_BUILDER_QUEUE_URL")
        put("context_builder_audience", "CONTEXT_BUILDER_AUDIENCE")
        put("answer_queue_url", "ANSWER_QUEUE_URL")
        put("answer_audience", "ANSWER_AUDIENCE")
        put("prompt_budget_tokens", "PROMPT_BUDGET_TOKENS")
        put("private_tenant", "PRIVATE_TENANT")
        put("llm_mode", "LLM_MODE")
        put("llm_base_url", "LLM_BASE_URL")
        put("llm_api_key", "LLM_API_KEY")
        put("llm_model", "LLM_MODEL")
        put("llm_low_model", "LLM_LOW_MODEL")
        put("min_top_score", "MIN_TOP_SCORE")
        put("min_margin", "MIN_MARGIN")
        put("rerank_provider", "RERANK_PROVIDER")
        put("rerank_url", "RERANK_URL")
        put("rerank_model", "RERANK_MODEL")
        put("rerank_bedrock_model_arn", "RERANK_BEDROCK_MODEL_ARN")
        put("rerank_timeout_ms", "RERANK_TIMEOUT_MS")
        put("llm_timeout_seconds", "LLM_TIMEOUT_SECONDS")
        put("llm_cost_in_per_1k", "LLM_COST_IN_PER_1K")
        put("llm_cost_out_per_1k", "LLM_COST_OUT_PER_1K")
        put("answer_prompt_version", "ANSWER_PROMPT_VERSION")
        put("nli_verify_enabled", "NLI_VERIFY_ENABLED")
        put("classifier_model_bucket", "CLASSIFIER_MODEL_BUCKET")
        put("classifier_model_prefix", "CLASSIFIER_MODEL_PREFIX")
        put("valkey_url", "VALKEY_URL")
        put("answer_stream_maxlen", "ANSWER_STREAM_MAXLEN")
        put("answer_stream_ttl_seconds", "ANSWER_STREAM_TTL_SECONDS")
        put("cancel_ttl_seconds", "CANCEL_TTL_SECONDS")
        put("edge_audience", "EDGE_AUDIENCE")
        put("edge_idle_timeout_seconds", "EDGE_IDLE_TIMEOUT_SECONDS")
        put("edge_keepalive_seconds", "EDGE_KEEPALIVE_SECONDS")
        put("stream_read_block_ms", "STREAM_READ_BLOCK_MS")
        put("temp_meta_table", "TEMP_META_TABLE")
        put("temp_chunks_bucket", "TEMP_CHUNKS_BUCKET")
        put("processed_bucket", "PROCESSED_BUCKET")
        put("quarantine_bucket", "QUARANTINE_BUCKET")
        put("pdf_queue_url", "PDF_QUEUE_URL")
        put("pii_queue_url", "PII_QUEUE_URL")
        put("temp_reg_queue_url", "TEMP_REG_QUEUE_URL")
        put("orchestrator_queue_url", "ORCHESTRATOR_QUEUE_URL")
        put("temp_meta_ttl_days", "TEMP_META_TTL_DAYS")
        put("pii_map_table", "PII_MAP_TABLE")
        put("pii_key_alias", "PII_KEY_ALIAS")
        put("ner_url", "NER_URL")
        put("ner_timeout_seconds", "NER_TIMEOUT_SECONDS")
        put("processed_event_bus", "PROCESSED_EVENT_BUS")
        put("embedding_queue_url", "EMBEDDING_QUEUE_URL")
        put("embedding_model", "EMBEDDING_MODEL")
        put("embedding_base_url", "EMBEDDING_BASE_URL", "LLM_BASE_URL")
        put("embedding_api_key", "EMBEDDING_API_KEY", "LLM_API_KEY")
        put("embedding_timeout_seconds", "EMBEDDING_TIMEOUT_SECONDS")
        put("embedding_cost_per_1k_tokens", "EMBEDDING_COST_PER_1K_TOKENS")
        put("chunks_table", "CHUNKS_TABLE")
        put("index_writer_queue_url", "INDEX_WRITER_QUEUE_URL")
        put("chunks_index_alias", "CHUNKS_INDEX_ALIAS")
        put("chunks_index_write_alias", "CHUNKS_INDEX_WRITE_ALIAS")
        put("chunks_index_version", "CHUNKS_INDEX_VERSION")
        put("index_template_path", "INDEX_TEMPLATE_PATH")
        put("index_number_of_replicas", "INDEX_NUMBER_OF_REPLICAS")
        put("index_old_version_retention_days", "INDEX_OLD_VERSION_RETENTION_DAYS")
        put("opensearch_timeout_seconds", "OPENSEARCH_TIMEOUT_SECONDS")
        put("opensearch_knn_ef_search", "OPENSEARCH_KNN_EF_SEARCH")
        put("opensearch_query_timeout_ms", "OPENSEARCH_QUERY_TIMEOUT_MS")
        put("retrieval_dense_only", "RETRIEVAL_DENSE_ONLY")
        put("otlp_endpoint", "OTEL_EXPORTER_OTLP_ENDPOINT")
        put("otlp_protocol", "OTEL_EXPORTER_OTLP_PROTOCOL")
        put("otlp_insecure", "OTEL_EXPORTER_OTLP_INSECURE")
        put("traces_enabled", "OTEL_TRACES_ENABLED")
        put("metrics_enabled", "OTEL_METRICS_ENABLED")
        return cls.model_validate(values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
