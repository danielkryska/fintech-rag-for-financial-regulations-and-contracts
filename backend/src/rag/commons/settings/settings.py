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

from pydantic import BaseModel, ConfigDict, SecretStr, field_validator, model_validator

DEFAULT_KEYCLOAK_URL = "http://localhost:8080"
DEFAULT_OIDC_REALM = "rag"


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
    """Immutable, validated configuration for one process."""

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
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None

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
        """The JWKS endpoint, defaulting to the Keycloak realm's certs URL."""
        return self.oidc_jwks_url or (
            f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/certs"
        )

    @property
    def token_url(self) -> str:
        """The token endpoint, defaulting to the Keycloak realm's token URL."""
        return self.oidc_token_url or (
            f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/token"
        )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        """Build settings from ``environ`` (defaults to ``os.environ``).

        Only the documented names are read; unrelated variables are ignored.
        """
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
        put("oidc_client_id", "OIDC_CLIENT_ID")
        put("oidc_client_secret", "OIDC_CLIENT_SECRET")
        put("otlp_endpoint", "OTEL_EXPORTER_OTLP_ENDPOINT")
        put("otlp_protocol", "OTEL_EXPORTER_OTLP_PROTOCOL")
        put("otlp_insecure", "OTEL_EXPORTER_OTLP_INSECURE")
        put("traces_enabled", "OTEL_TRACES_ENABLED")
        put("metrics_enabled", "OTEL_METRICS_ENABLED")
        return cls.model_validate(values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, parsed once."""
    return Settings.from_env()


def reset_settings_cache() -> None:
    """Clear the cached settings; used by tests and local tooling."""
    get_settings.cache_clear()
