"""The model adapter: one interface, one implementation per profile.

AWS uses Bedrock ``InvokeModel`` with ``amazon.titan-embed-text-v2:0``; the local
profile uses ``bge-m3`` on the OpenAI/Ollama-compatible embeddings endpoint
(ADR-0023). Both return 1024-dimensional unit vectors, and vectors from different
models are never mixed (ADR-0009), so the adapter identity is checked against the
job before any call. The service bounds a call to 16 texts; the Bedrock adapter
issues one ``InvokeModel`` per text because that API is single-input.
"""

from __future__ import annotations

import asyncio
import json
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings

EMBEDDING_DIMENSIONS = 1024
_THROTTLING_CODES = frozenset(
    {"ThrottlingException", "Throttling", "TooManyRequestsException", "ServiceQuotaExceeded"}
)


@dataclass(frozen=True, slots=True)
class EmbeddingBatch:
    vectors: tuple[tuple[float, ...], ...]
    input_tokens: int = 0


class ModelAdapter(ABC):
    @property
    @abstractmethod
    def model_id(self) -> str: ...

    @abstractmethod
    async def embed(self, texts: Sequence[str]) -> EmbeddingBatch: ...


class BedrockTitanAdapter(ModelAdapter):
    def __init__(self, session: AwsSessionFactory, model_id: str) -> None:
        self._session = session
        self._model_id = model_id

    @property
    def model_id(self) -> str:
        return self._model_id

    async def embed(self, texts: Sequence[str]) -> EmbeddingBatch:
        async with self._session.client("bedrock-runtime") as client:
            results = await asyncio.gather(
                *(self._invoke(client, text) for text in texts),
            )
        return EmbeddingBatch(
            vectors=tuple(vector for vector, _ in results),
            input_tokens=sum(tokens for _, tokens in results),
        )

    async def _invoke(
        self,
        client: Any,
        text: str,
    ) -> tuple[tuple[float, ...], int]:
        body = json.dumps(
            {
                "inputText": text,
                "dimensions": EMBEDDING_DIMENSIONS,
                "normalize": True,
            }
        )
        try:
            response = await client.invoke_model(
                modelId=self._model_id,
                contentType="application/json",
                accept="application/json",
                body=body,
            )
            raw = await response["body"].read()
        except ClientError as exc:
            raise _model_error(exc) from exc
        try:
            payload = json.loads(raw)
            vector = tuple(float(value) for value in payload["embedding"])
            tokens = int(payload.get("inputTextTokenCount", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the embedding model returned an unexpected response",
                cause=exc,
            ) from exc
        return _unit_normalise(vector), tokens


class OllamaBgeM3Adapter(ModelAdapter):
    def __init__(
        self,
        model_id: str,
        *,
        base_url: str,
        api_key: str | None,
        timeout_seconds: float,
    ) -> None:
        self._model_id = model_id
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds

    @property
    def model_id(self) -> str:
        return self._model_id

    async def embed(self, texts: Sequence[str]) -> EmbeddingBatch:
        if not self._base_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the embedding endpoint is not configured",
            )
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(
                    f"{self._base_url}/embeddings",
                    headers=headers,
                    json={
                        "model": self._model_id,
                        "input": list(texts),
                        "encoding_format": "float",
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.TimeoutException as exc:
            raise TransientError(
                ErrorCode.TIMEOUT,
                "the embedding endpoint timed out",
                cause=exc,
            ) from exc
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the embedding endpoint is unavailable",
                cause=exc,
            ) from exc
        except ValueError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the embedding endpoint returned invalid JSON",
                cause=exc,
            ) from exc
        return _parse_openai_batch(payload, len(texts))


def build_model_adapter(settings: Settings) -> ModelAdapter:
    if settings.app_env == "local":
        api_key = (
            settings.embedding_api_key.get_secret_value()
            if settings.embedding_api_key is not None
            else None
        )
        return OllamaBgeM3Adapter(
            settings.embedding_model,
            base_url=settings.embedding_base_url,
            api_key=api_key,
            timeout_seconds=settings.embedding_timeout_seconds,
        )
    return BedrockTitanAdapter(AwsSessionFactory(settings), settings.embedding_model)


def _parse_openai_batch(payload: Any, expected: int) -> EmbeddingBatch:
    try:
        data = payload["data"]
        if not isinstance(data, list) or len(data) != expected:
            raise ValueError("unexpected embedding count")
        ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
        vectors = tuple(
            _unit_normalise(tuple(float(value) for value in item["embedding"])) for item in ordered
        )
        usage = payload.get("usage") or {}
        tokens = int(usage.get("total_tokens", 0))
    except (KeyError, TypeError, ValueError) as exc:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the embedding endpoint returned an unexpected response",
            cause=exc,
        ) from exc
    return EmbeddingBatch(vectors=vectors, input_tokens=tokens)


def _unit_normalise(vector: Sequence[float]) -> tuple[float, ...]:
    values = tuple(float(value) for value in vector)
    if len(values) != EMBEDDING_DIMENSIONS:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the embedding model returned an unexpected dimension",
        )
    norm = math.sqrt(math.fsum(value * value for value in values))
    if norm == 0.0 or not math.isfinite(norm):
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the embedding model returned a zero vector",
        )
    return tuple(value / norm for value in values)


def _model_error(exc: ClientError) -> TransientError:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    code = str(error.get("Code", ""))
    error_code = (
        ErrorCode.THROTTLED if code in _THROTTLING_CODES else ErrorCode.DEPENDENCY_UNAVAILABLE
    )
    return TransientError(error_code, "the embedding model is unavailable", cause=exc)
