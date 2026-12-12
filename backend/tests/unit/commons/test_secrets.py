from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from botocore.exceptions import ClientError

from rag.commons.aws.secrets import SecretValueProvider
from rag.commons.errors import ErrorCode, TransientError

SECRET_ARN = "arn:aws:secretsmanager:eu-central-1:1:secret:llm"


class FakeClient:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self.response = response
        self.calls = 0

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_secret_value(self, *, SecretId: str) -> dict[str, Any]:
        self.calls += 1
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _provider(
    client: FakeClient,
    *,
    ttl_seconds: float = 300.0,
) -> tuple[SecretValueProvider, list[float]]:
    now = [0.0]
    provider = SecretValueProvider(
        FakeSession(client),  # type: ignore[arg-type]
        SECRET_ARN,
        ttl_seconds=ttl_seconds,
        clock=lambda: now[0],
    )
    return provider, now


def test_a_json_secret_returns_the_api_key() -> None:
    client = FakeClient({"SecretString": json.dumps({"api_key": "secret-key"})})
    provider, _ = _provider(client)

    assert asyncio.run(provider.get()) == "secret-key"


def test_a_plain_string_secret_is_returned_as_is() -> None:
    client = FakeClient({"SecretString": "plain-secret"})
    provider, _ = _provider(client)

    assert asyncio.run(provider.get()) == "plain-secret"


def test_the_value_is_cached_until_the_ttl_expires() -> None:
    client = FakeClient({"SecretString": "plain-secret"})
    provider, now = _provider(client, ttl_seconds=300.0)

    assert asyncio.run(provider.get()) == "plain-secret"
    now[0] = 100.0
    assert asyncio.run(provider.get()) == "plain-secret"
    assert client.calls == 1

    now[0] = 301.0
    assert asyncio.run(provider.get()) == "plain-secret"
    assert client.calls == 2


def test_a_read_failure_is_transient_and_carries_no_value() -> None:
    error = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "denied"}},
        "GetSecretValue",
    )
    provider, _ = _provider(FakeClient(error))

    with pytest.raises(TransientError) as raised:
        asyncio.run(provider.get())

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE
    assert "plain-secret" not in str(raised.value)


def test_an_empty_arn_returns_none_without_a_call() -> None:
    client = FakeClient({"SecretString": "unused"})
    provider = SecretValueProvider(FakeSession(client), "")  # type: ignore[arg-type]

    assert asyncio.run(provider.get()) is None
    assert client.calls == 0


def test_a_secret_without_a_string_value_is_transient() -> None:
    provider, _ = _provider(FakeClient({"SecretBinary": b"binary"}))

    with pytest.raises(TransientError):
        asyncio.run(provider.get())
