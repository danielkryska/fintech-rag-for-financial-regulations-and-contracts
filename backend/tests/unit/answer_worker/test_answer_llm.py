from __future__ import annotations

import asyncio
import json

import answer_llm_fakes as answer_llm_fakes_module
import httpx
import pytest
from answer_fakes import make_ready
from answer_llm_fakes import DeterministicChatClient

from rag.answer_worker.business.models import ChatUsage
from rag.answer_worker.repositories import llm as llm_module
from rag.answer_worker.repositories.llm import OpenAIChatClient
from rag.commons.errors import ErrorCode, PermanentError, TransientError


def _run(coro):
    return asyncio.run(coro)


def _collect(client, prompt=None, *, cancel_after: int | None = None):
    chunks: list[str] = []
    state = {"calls": 0}

    async def on_token(text: str) -> None:
        chunks.append(text)

    async def should_cancel() -> bool:
        state["calls"] += 1
        return cancel_after is not None and state["calls"] > cancel_after

    usage = _run(
        client.stream(
            prompt or make_ready().prompt,
            on_token=on_token,
            should_cancel=should_cancel,
        )
    )
    return chunks, usage


def test_the_deterministic_double_streams_a_structured_cited_answer(monkeypatch) -> None:
    monkeypatch.setattr(answer_llm_fakes_module, "count_tokens", lambda text: len(text.split()))
    client = DeterministicChatClient(model_id="local-test-double")

    chunks, usage = _collect(client)

    payload = json.loads("".join(chunks))
    assert payload["segments"] == ["<Person_17> is not liable for indirect losses [1]."]
    assert payload["citations"] == [1]
    assert usage.model == "local-test-double"
    assert usage.tokens_in > 0
    assert usage.cancelled is False


def test_the_deterministic_double_honours_cancel(monkeypatch) -> None:
    monkeypatch.setattr(answer_llm_fakes_module, "count_tokens", lambda text: len(text.split()))
    client = DeterministicChatClient()

    _, usage = _collect(client, cancel_after=0)

    assert usage.cancelled is True


def _mock_client(body: str, status: int = 200) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            text=body,
            headers={"content-type": "text/event-stream"},
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_the_openai_client_reads_the_key_from_the_secret_provider() -> None:
    seen: list[str | None] = []

    async def provider() -> str:
        return "from-secret"

    async def no_cancel() -> bool:
        return False

    async def on_token(text: str) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return httpx.Response(
            200,
            text="data: [DONE]\n\n",
            headers={"content-type": "text/event-stream"},
        )

    client = OpenAIChatClient(
        base_url="http://llm/v1",
        api_key_provider=provider,
        model="model",
        timeout_seconds=1.0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    _run(
        client.stream(
            make_ready().prompt,
            on_token=on_token,
            should_cancel=no_cancel,
        )
    )

    assert seen == ["Bearer from-secret"]


def test_the_openai_client_streams_and_captures_usage() -> None:
    body = (
        'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"world"}}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":2}}\n\n'
        "data: [DONE]\n\n"
    )
    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=_mock_client(body),
    )

    chunks, usage = _collect(client)

    assert "".join(chunks) == "Hello world"
    assert usage.tokens_in == 7
    assert usage.tokens_out == 2
    assert usage.model == "local-model"


def test_the_openai_client_requests_json_and_sends_the_schema_instruction() -> None:
    requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"{}"}}]}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    _collect(client)

    body = requests[0]
    assert body["response_format"] == {"type": "json_object"}
    messages = body["messages"]
    assert isinstance(messages, list)
    assert '"segments"' in str(messages[1]["content"])
    assert "citations" in str(messages[1]["content"])


def test_the_openai_client_returns_transient_on_server_error() -> None:
    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=_mock_client("boom", status=500),
    )

    with pytest.raises(TransientError):
        _collect(client)


def test_the_openai_client_returns_permanent_on_client_error() -> None:
    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=_mock_client("bad", status=400),
    )

    with pytest.raises(PermanentError) as raised:
        _collect(client)

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_the_openai_client_returns_transient_on_a_malformed_stream_chunk() -> None:
    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=_mock_client("data: {not json\n\n"),
    )

    with pytest.raises(TransientError) as raised:
        _collect(client)

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_the_openai_client_returns_transient_on_a_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(TransientError) as raised:
        _collect(client)

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def test_the_openai_client_requires_a_base_url() -> None:
    client = OpenAIChatClient(
        base_url="",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
    )

    with pytest.raises(PermanentError) as raised:
        _collect(client)

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_an_empty_usage_falls_back_to_counting(monkeypatch) -> None:
    monkeypatch.setattr(llm_module, "count_tokens", lambda text: len(text.split()))
    body = 'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: [DONE]\n\n'
    client = OpenAIChatClient(
        base_url="http://llm.test/v1",
        api_key=None,
        model="local-model",
        timeout_seconds=5,
        http_client=_mock_client(body),
    )

    _, usage = _collect(client)

    assert isinstance(usage, ChatUsage)
    assert usage.tokens_in >= 0
    assert usage.tokens_out >= 0
