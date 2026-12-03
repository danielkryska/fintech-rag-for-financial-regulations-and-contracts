"""JwksRepository: 2 s fetch timeout, exactly one retry on a transient failure."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from rag.authorizer.repositories.jwks import (
    JWKS_FETCH_TIMEOUT_SECONDS,
    JwksRepository,
)


class FlakyJwksClient:
    def __init__(self, failures: int, error: Exception | None = None) -> None:
        self.failures = failures
        self.error = error or PyJWKClientConnectionError("jwks endpoint is down")
        self.calls = 0

    def get_signing_key_from_jwt(self, token: str) -> Any:
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        return SimpleNamespace(key="public-key")


def _repository(client: FlakyJwksClient, **kwargs: Any) -> JwksRepository:
    return JwksRepository(
        "https://idp.example/realms/rag/protocol/openid-connect/certs",
        client_factory=lambda uri, *, timeout, lifespan: client,
        **kwargs,
    )


def test_default_jwks_fetch_timeout_is_two_seconds() -> None:
    assert JWKS_FETCH_TIMEOUT_SECONDS == 2.0
    assert _repository(FlakyJwksClient(0)).timeout_seconds == 2.0


def test_client_is_built_with_the_timeout_and_cache_lifespan() -> None:
    captured: dict[str, Any] = {}

    def factory(uri: str, *, timeout: float, lifespan: float) -> FlakyJwksClient:
        captured.update(uri=uri, timeout=timeout, lifespan=lifespan)
        return FlakyJwksClient(0)

    JwksRepository("https://idp.example/certs", client_factory=factory)

    assert captured == {
        "uri": "https://idp.example/certs",
        "timeout": 2.0,
        "lifespan": 600.0,
    }


def test_transient_fetch_failure_is_retried_exactly_once() -> None:
    client = FlakyJwksClient(failures=1)
    repository = _repository(client)

    signing_key = repository.get_signing_key_from_jwt("a-token")

    assert signing_key.key == "public-key"
    assert client.calls == 2


def test_a_persistent_transient_failure_fails_after_one_retry() -> None:
    client = FlakyJwksClient(failures=10)
    repository = _repository(client)

    with pytest.raises(PyJWKClientConnectionError):
        repository.get_signing_key_from_jwt("a-token")

    assert client.calls == 2


def test_a_non_transient_error_is_not_retried() -> None:
    client = FlakyJwksClient(failures=1, error=PyJWKClientError("unknown kid"))
    repository = _repository(client)

    with pytest.raises(PyJWKClientError):
        repository.get_signing_key_from_jwt("a-token")

    assert client.calls == 1


def test_rejects_a_non_positive_timeout() -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        JwksRepository("https://idp.example/certs", timeout_seconds=0)


def test_rejects_negative_retries() -> None:
    with pytest.raises(ValueError, match="retries"):
        JwksRepository("https://idp.example/certs", retries=-1)
