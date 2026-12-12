from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from rag.answer_worker.business.costs import cost_usd, count_tokens
from rag.answer_worker.business.models import ChatUsage
from rag.answer_worker.business.prompt_render import render_user_message
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import AnswerPrompt

TokenSink = Callable[[str], Awaitable[None]]
CancelCheck = Callable[[], Awaitable[bool]]
ApiKeyProvider = Callable[[], Awaitable[str | None]]

_HTTP_BAD_REQUEST = 400
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500


class ChatClient(ABC):
    @property
    @abstractmethod
    def model_id(self) -> str: ...

    @abstractmethod
    async def stream(
        self,
        prompt: AnswerPrompt,
        *,
        on_token: TokenSink,
        should_cancel: CancelCheck,
        model: str | None = None,
    ) -> ChatUsage: ...


class DeterministicChatClient(ChatClient):
    """Deterministic test double: a short cited answer with the first placeholder."""

    def __init__(
        self,
        model_id: str = "local-test-double",
        *,
        chunk_size: int = 12,
        in_per_1k: float = 0.0,
        out_per_1k: float = 0.0,
    ) -> None:
        self._model_id = model_id
        self._chunk_size = max(1, chunk_size)
        self._in_per_1k = in_per_1k
        self._out_per_1k = out_per_1k

    @property
    def model_id(self) -> str:
        return self._model_id

    async def stream(
        self,
        prompt: AnswerPrompt,
        *,
        on_token: TokenSink,
        should_cancel: CancelCheck,
        model: str | None = None,
    ) -> ChatUsage:
        selected = model or self._model_id
        key = prompt.allowedKeys[0] if prompt.allowedKeys else "The supplier"
        text = json.dumps(
            {
                "segments": [f"{key} is not liable for indirect losses [1]."],
                "citations": [1],
            }
        )
        tokens_in = count_tokens(prompt.system) + count_tokens(render_user_message(prompt))
        tokens_out = count_tokens(text)
        for start in range(0, len(text), self._chunk_size):
            if await should_cancel():
                return ChatUsage(tokens_in, tokens_out, selected, 0.0, cancelled=True)
            await on_token(text[start : start + self._chunk_size])
        cost = cost_usd(
            tokens_in,
            tokens_out,
            in_per_1k=self._in_per_1k,
            out_per_1k=self._out_per_1k,
        )
        return ChatUsage(tokens_in, tokens_out, selected, cost)


class OpenAIChatClient(ChatClient):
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

    @property
    def model_id(self) -> str:
        return self._model

    async def stream(
        self,
        prompt: AnswerPrompt,
        *,
        on_token: TokenSink,
        should_cancel: CancelCheck,
        model: str | None = None,
    ) -> ChatUsage:
        if not self._base_url:
            raise PermanentError(ErrorCode.CONFIGURATION, "the LLM base URL is not configured")
        selected = model or self._model
        payload = {
            "model": selected,
            "messages": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": render_user_message(prompt)},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json"}
        api_key = await self._resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        url = f"{self._base_url}/chat/completions"
        answer_parts: list[str] = []
        usage: dict[str, Any] | None = None
        cancelled = False

        client = self._http_client or httpx.AsyncClient(timeout=self._timeout_seconds)
        try:
            async with client.stream("POST", url, json=payload, headers=headers) as response:
                _raise_for_status(response)
                async for line in response.aiter_lines():
                    if await should_cancel():
                        cancelled = True
                        break
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        break
                    chunk = _json_object(data)
                    raw_usage = chunk.get("usage")
                    if isinstance(raw_usage, dict):
                        usage = raw_usage
                    text = _delta_text(chunk)
                    if text:
                        answer_parts.append(text)
                        await on_token(text)
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the LLM provider is unavailable",
                cause=exc,
            ) from exc
        finally:
            if self._http_client is None:
                await client.aclose()

        answer = "".join(answer_parts)
        tokens_in = (
            _usage_int(usage, "prompt_tokens")
            if usage is not None
            else count_tokens(prompt.system) + count_tokens(render_user_message(prompt))
        )
        tokens_out = (
            _usage_int(usage, "completion_tokens") if usage is not None else count_tokens(answer)
        )
        cost = cost_usd(
            tokens_in,
            tokens_out,
            in_per_1k=self._in_per_1k,
            out_per_1k=self._out_per_1k,
        )
        return ChatUsage(tokens_in, tokens_out, selected, cost, cancelled=cancelled)

    async def _resolve_api_key(self) -> str | None:
        if self._api_key is not None:
            return self._api_key
        if self._api_key_provider is None:
            return None
        return await self._api_key_provider()


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code == _HTTP_TOO_MANY_REQUESTS or (
        response.status_code >= _HTTP_SERVER_ERROR
    ):
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the LLM provider is unavailable",
        )
    if response.status_code >= _HTTP_BAD_REQUEST:
        raise PermanentError(
            ErrorCode.CONFIGURATION,
            "the LLM provider rejected the request",
        )


def _json_object(data: str) -> dict[str, Any]:
    try:
        payload = json.loads(data)
    except ValueError as exc:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the LLM provider returned malformed JSON",
            cause=exc,
        ) from exc
    if not isinstance(payload, dict):
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the LLM provider returned malformed JSON",
        )
    return payload


def _delta_text(chunk: dict[str, Any]) -> str:
    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    delta = first.get("delta")
    if not isinstance(delta, dict):
        return ""
    content = delta.get("content")
    return content if isinstance(content, str) else ""


def _usage_int(usage: dict[str, Any], name: str) -> int:
    value = usage.get(name, 0)
    return int(value) if isinstance(value, (int, float)) and value >= 0 else 0
