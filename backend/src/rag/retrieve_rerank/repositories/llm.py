"""One query rewrite through the OpenAI-standard chat-completions client.

The rewrite is a non-streaming call at temperature 0. Its token usage and cost
are returned to the caller so the retrieval audit accounts for the spend; when
the provider omits ``usage`` the client counts the tokens locally and marks the
result as unreported.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from rag.commons.aws import AwsSessionFactory
from rag.commons.aws.secrets import SecretValueProvider
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.retrieve_rerank.business.costs import cost_usd, count_tokens

_HTTP_BAD_REQUEST = 400
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500
_MAX_REWRITE_CHARS = 2_000
_COST_SCALE = 1_000_000
ApiKeyProvider = Callable[[], Awaitable[str | None]]
_SYSTEM = (
    "Rewrite the user's question into a short search query for a regulatory corpus. "
    "Keep every typed placeholder exactly as written. Return only the rewritten question."
)


@dataclass(frozen=True, slots=True)
class RewriteUsage:
    tokens_in: int
    tokens_out: int
    cost_usd: float
    reported: bool

    def counts(self) -> dict[str, int]:
        return {
            "rewriteTokensIn": self.tokens_in,
            "rewriteTokensOut": self.tokens_out,
            "rewriteCostUsdMicros": round(self.cost_usd * _COST_SCALE),
            "rewriteUsageReported": 1 if self.reported else 0,
        }


@dataclass(frozen=True, slots=True)
class RewriteResult:
    text: str
    usage: RewriteUsage


class QueryRewriter(ABC):
    @abstractmethod
    async def rewrite(self, question: str) -> RewriteResult: ...


class OpenAiQueryRewriter(QueryRewriter):
    def __init__(  # noqa: PLR0913 - one client's explicit configuration
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        api_key_provider: ApiKeyProvider | None = None,
        model: str,
        timeout_seconds: float,
        in_per_1k: float = 0.0,
        out_per_1k: float = 0.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._api_key_provider = api_key_provider
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._in_per_1k = in_per_1k
        self._out_per_1k = out_per_1k
        self._http_client = http_client

    async def rewrite(self, question: str) -> RewriteResult:
        if not self._base_url:
            raise PermanentError(ErrorCode.CONFIGURATION, "the LLM base URL is not configured")
        headers = {"Content-Type": "application/json"}
        api_key = await self._resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": question},
            ],
            "temperature": 0,
            "stream": False,
        }
        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    f"{self._base_url}/chat/completions",
                    json=body,
                    headers=headers,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(
                        f"{self._base_url}/chat/completions",
                        json=body,
                        headers=headers,
                    )
        except httpx.HTTPError as exc:
            raise _rewrite_unavailable(exc) from exc
        if response.status_code == _HTTP_TOO_MANY_REQUESTS or (
            response.status_code >= _HTTP_SERVER_ERROR
        ):
            raise _rewrite_unavailable()
        if response.status_code >= _HTTP_BAD_REQUEST:
            raise PermanentError(ErrorCode.CONFIGURATION, "the rewrite request was rejected")
        content, provider_usage = _completion(response)
        text = content.strip()[:_MAX_REWRITE_CHARS]
        usage = _usage(provider_usage, question, text, self._in_per_1k, self._out_per_1k)
        return RewriteResult(text=text, usage=usage)

    async def _resolve_api_key(self) -> str | None:
        if self._api_key is not None:
            return self._api_key
        if self._api_key_provider is None:
            return None
        return await self._api_key_provider()


def build_query_rewriter(
    settings: Settings,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> QueryRewriter | None:
    if settings.rerank_provider == "none" or not settings.llm_base_url:
        return None
    provider = (
        SecretValueProvider(AwsSessionFactory(settings), settings.llm_secret_arn)
        if settings.llm_secret_arn
        else None
    )
    return OpenAiQueryRewriter(
        base_url=settings.llm_base_url,
        api_key_provider=provider.get if provider is not None else None,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
        in_per_1k=settings.llm_cost_in_per_1k,
        out_per_1k=settings.llm_cost_out_per_1k,
        http_client=http_client,
    )


def _completion(response: httpx.Response) -> tuple[str, dict[str, Any] | None]:
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise _rewrite_unavailable(exc) from exc
    if not isinstance(payload, dict):
        raise _rewrite_unavailable()
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise _rewrite_unavailable()
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise _rewrite_unavailable()
    usage = payload.get("usage")
    return content, usage if isinstance(usage, dict) else None


def _usage(
    provider_usage: dict[str, Any] | None,
    question: str,
    answer: str,
    in_per_1k: float,
    out_per_1k: float,
) -> RewriteUsage:
    tokens_in = _usage_int(provider_usage, "prompt_tokens")
    tokens_out = _usage_int(provider_usage, "completion_tokens")
    reported = tokens_in is not None and tokens_out is not None
    if tokens_in is None:
        tokens_in = count_tokens(_SYSTEM) + count_tokens(question)
    if tokens_out is None:
        tokens_out = count_tokens(answer)
    return RewriteUsage(
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd(tokens_in, tokens_out, in_per_1k=in_per_1k, out_per_1k=out_per_1k),
        reported=reported,
    )


def _usage_int(usage: dict[str, Any] | None, name: str) -> int | None:
    if usage is None:
        return None
    value = usage.get(name)
    return value if isinstance(value, int) and value >= 0 else None


def _rewrite_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the query rewriter is unavailable",
        cause=cause,
    )


__all__ = [
    "OpenAiQueryRewriter",
    "QueryRewriter",
    "RewriteResult",
    "RewriteUsage",
    "build_query_rewriter",
]
