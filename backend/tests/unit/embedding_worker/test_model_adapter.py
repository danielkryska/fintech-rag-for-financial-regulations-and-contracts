from __future__ import annotations

import asyncio
import json
import math
from typing import Any

import httpx
import pytest
import respx
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.embedding_worker.repositories.model_adapter import (
    EMBEDDING_DIMENSIONS,
    BedrockTitanAdapter,
    OllamaBgeM3Adapter,
    _unit_normalise,
)

BASE_URL = "http://localhost:11434/v1"


def _vector(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (EMBEDDING_DIMENSIONS - 2)


class FakeBody:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = json.dumps(payload).encode("utf-8")

    async def read(self) -> bytes:
        return self._payload


class FakeBedrockClient:
    def __init__(self, payload: dict[str, Any] | None = None, *, error: Exception | None = None):
        self.payload = payload or {}
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeBedrockClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def invoke_model(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"body": FakeBody(self.payload)}


class FakeSession:
    def __init__(self, client: FakeBedrockClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeBedrockClient:
        return self._client


def _bedrock(client: FakeBedrockClient) -> BedrockTitanAdapter:
    return BedrockTitanAdapter(  # type: ignore[arg-type]
        FakeSession(client),
        "amazon.titan-embed-text-v2:0",
    )


def client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


def test_bedrock_normalises_its_vectors_and_sends_the_dimension() -> None:
    client = FakeBedrockClient({"embedding": _vector(3.0, 4.0), "inputTextTokenCount": 7})

    batch = asyncio.run(_bedrock(client).embed(["hello"]))

    assert batch.input_tokens == 7
    assert math.isclose(sum(value * value for value in batch.vectors[0]), 1.0)
    assert batch.vectors[0][0] == pytest.approx(0.6)
    assert batch.vectors[0][1] == pytest.approx(0.8)
    sent = json.loads(client.calls[0]["body"])
    assert sent == {"inputText": "hello", "dimensions": 1024, "normalize": True}
    assert client.calls[0]["modelId"] == "amazon.titan-embed-text-v2:0"


def test_bedrock_issues_one_invoke_per_text() -> None:
    client = FakeBedrockClient({"embedding": _vector(1.0, 0.0), "inputTextTokenCount": 2})

    batch = asyncio.run(_bedrock(client).embed(["one", "two"]))

    assert len(client.calls) == 2
    assert batch.input_tokens == 4
    assert len(batch.vectors) == 2


def test_bedrock_throttling_is_transient_throttled() -> None:
    client = FakeBedrockClient(error=client_error("ThrottlingException", 429))

    with pytest.raises(TransientError) as caught:
        asyncio.run(_bedrock(client).embed(["hello"]))

    assert caught.value.code is ErrorCode.THROTTLED


def test_bedrock_other_errors_are_transient_dependency_failures() -> None:
    client = FakeBedrockClient(error=client_error("ServiceUnavailableException", 503))

    with pytest.raises(TransientError) as caught:
        asyncio.run(_bedrock(client).embed(["hello"]))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_bedrock_rejects_an_unexpected_dimension() -> None:
    client = FakeBedrockClient({"embedding": [0.6, 0.8], "inputTextTokenCount": 2})

    with pytest.raises(TransientError):
        asyncio.run(_bedrock(client).embed(["hello"]))


@respx.mock
def test_local_adapter_normalises_and_sends_every_input() -> None:
    route = respx.post(f"{BASE_URL}/embeddings").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"index": 0, "embedding": _vector(3.0, 4.0)},
                    {"index": 1, "embedding": _vector(0.0, 2.0)},
                ],
                "usage": {"total_tokens": 9},
            },
        )
    )
    adapter = OllamaBgeM3Adapter(
        "bge-m3",
        base_url=BASE_URL,
        api_key="local-key",
        timeout_seconds=5.0,
    )

    batch = asyncio.run(adapter.embed(["one", "two"]))

    assert [len(vector) for vector in batch.vectors] == [EMBEDDING_DIMENSIONS] * 2
    assert batch.vectors[0][0] == pytest.approx(0.6)
    assert batch.vectors[1][1] == pytest.approx(1.0)
    assert batch.input_tokens == 9
    request = route.calls[0].request
    assert request.headers["Authorization"] == "Bearer local-key"
    assert json.loads(request.content)["input"] == ["one", "two"]
    assert json.loads(request.content)["model"] == "bge-m3"


@respx.mock
def test_local_http_error_is_transient() -> None:
    respx.post(f"{BASE_URL}/embeddings").mock(return_value=httpx.Response(503))
    adapter = OllamaBgeM3Adapter(
        "bge-m3",
        base_url=BASE_URL,
        api_key=None,
        timeout_seconds=5.0,
    )

    with pytest.raises(TransientError):
        asyncio.run(adapter.embed(["one"]))


def test_local_missing_base_url_is_permanent_configuration() -> None:
    adapter = OllamaBgeM3Adapter(
        "bge-m3",
        base_url="",
        api_key=None,
        timeout_seconds=5.0,
    )

    with pytest.raises(PermanentError) as caught:
        asyncio.run(adapter.embed(["one"]))

    assert caught.value.code is ErrorCode.CONFIGURATION


def test_unit_normalise_rejects_a_zero_vector() -> None:
    with pytest.raises(TransientError):
        _unit_normalise([0.0] * EMBEDDING_DIMENSIONS)
