"""Cross-encoder reranking: TEI locally, Bedrock Rerank on AWS.

One ``RerankRepository`` contract scores a query against the top-20 passages.
The adapter is chosen by profile; the business layer never imports a provider
SDK. A timeout or an outage is reported to the caller as a transient error so
the service can keep the fused order.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, Literal

import httpx

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings

RerankProvider = Literal["none", "tei", "bedrock"]

_HTTP_BAD_REQUEST = 400
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500
DEFAULT_BEDROCK_MODEL = "amazon.rerank-v1:0"


class RerankRepository(ABC):
    @abstractmethod
    async def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


class TeiRerankRepository(RerankRepository):
    def __init__(
        self,
        base_url: str,
        *,
        model: str,
        timeout_seconds: float,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not self._base_url:
            raise PermanentError(ErrorCode.CONFIGURATION, "the reranker URL is not configured")
        body = {
            "query": query,
            "texts": list(passages),
            "model": self._model,
            "truncate": True,
        }
        try:
            if self._http_client is not None:
                response = await self._http_client.post(f"{self._base_url}/rerank", json=body)
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(f"{self._base_url}/rerank", json=body)
        except httpx.HTTPError as exc:
            raise _reranker_unavailable(exc) from exc
        if response.status_code == _HTTP_TOO_MANY_REQUESTS or (
            response.status_code >= _HTTP_SERVER_ERROR
        ):
            raise _reranker_unavailable()
        if response.status_code >= _HTTP_BAD_REQUEST:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the reranker rejected the request",
            )
        return _align_scores(_payload(response), len(passages))


class BedrockRerankRepository(RerankRepository):
    def __init__(
        self,
        session: AwsSessionFactory,
        *,
        model_arn: str,
        timeout_seconds: float,
    ) -> None:
        self._session = session
        self._model_arn = model_arn
        self._timeout_seconds = timeout_seconds

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        request: dict[str, Any] = {
            "queries": [{"type": "TEXT", "textQuery": {"text": query}}],
            "sources": [
                {
                    "type": "INLINE",
                    "inlineDocumentSource": {
                        "type": "TEXT",
                        "textDocument": {"text": passage},
                    },
                }
                for passage in passages
            ],
            "rerankingConfiguration": {
                "type": "BEDROCK_RERANKING_MODEL",
                "bedrockRerankingConfiguration": {
                    "modelConfiguration": {"modelArn": self._model_arn},
                    "numberOfResults": len(passages),
                },
            },
        }
        try:
            async with self._session.client("bedrock-agent-runtime") as client:
                response = await client.rerank(**request)
        except Exception as exc:  # the SDK raises provider-specific errors
            raise _reranker_unavailable(exc) from exc
        return _align_scores(response, len(passages))


def build_rerank_repository(
    settings: Settings,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> RerankRepository | None:
    provider = settings.rerank_provider
    if provider == "none":
        return None
    timeout_seconds = settings.rerank_timeout_ms / 1000.0
    if provider == "tei":
        if not settings.rerank_url:
            raise PermanentError(ErrorCode.CONFIGURATION, "the reranker URL is not configured")
        return TeiRerankRepository(
            settings.rerank_url,
            model=settings.rerank_model,
            timeout_seconds=timeout_seconds,
            http_client=http_client,
        )
    model_arn = settings.rerank_bedrock_model_arn or _bedrock_model_arn(
        settings.aws_region,
        DEFAULT_BEDROCK_MODEL,
    )
    return BedrockRerankRepository(
        AwsSessionFactory(settings),
        model_arn=model_arn,
        timeout_seconds=timeout_seconds,
    )


def _bedrock_model_arn(region: str, model: str) -> str:
    return f"arn:aws:bedrock:{region}::foundation-model/{model}"


def _payload(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise _reranker_unavailable(exc) from exc


def _align_scores(payload: Any, count: int) -> list[float]:
    raw = payload.get("results") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        raise _reranker_unavailable()
    scores = [0.0] * count
    for item in raw:
        if not isinstance(item, dict):
            raise _reranker_unavailable()
        index = item.get("index")
        score = item.get("score", item.get("relevanceScore"))
        if not isinstance(index, int) or index < 0 or index >= count:
            raise _reranker_unavailable()
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            scores[index] = max(0.0, float(score))
    return scores


def _reranker_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the reranker is unavailable",
        cause=cause,
    )


__all__ = [
    "BedrockRerankRepository",
    "RerankProvider",
    "RerankRepository",
    "TeiRerankRepository",
    "build_rerank_repository",
]
