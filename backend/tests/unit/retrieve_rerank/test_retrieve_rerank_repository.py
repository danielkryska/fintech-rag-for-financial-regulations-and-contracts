from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.retrieve_rerank.repositories.llm import (
    OpenAiQueryRewriter,
    build_query_rewriter,
)
from rag.retrieve_rerank.repositories.rerank import (
    BedrockRerankRepository,
    TeiRerankRepository,
    build_rerank_repository,
)


class FakeHttpClient:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.calls: list[tuple[str, dict[str, Any], dict[str, str] | None]] = []

    async def post(
        self,
        url: str,
        *,
        json: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        self.calls.append((url, json, headers))
        return self.response


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "rerank_provider": "tei",
        "rerank_url": "http://tei:8080",
        "rerank_model": "BAAI/bge-reranker-v2-m3",
        "rerank_timeout_ms": 2_000,
        "aws_region": "eu-central-1",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _tei(client: FakeHttpClient) -> TeiRerankRepository:
    return TeiRerankRepository(
        "http://tei:8080",
        model="BAAI/bge-reranker-v2-m3",
        timeout_seconds=2.0,
        http_client=client,  # type: ignore[arg-type]
    )


def test_tei_sends_the_query_and_texts_and_aligns_the_scores() -> None:
    client = FakeHttpClient(
        httpx.Response(
            200,
            json=[{"index": 1, "score": 0.2}, {"index": 0, "score": 0.9}],
        )
    )

    scores = asyncio.run(_tei(client).score("question", ["first", "second"]))

    assert scores == [0.9, 0.2]
    url, body, _ = client.calls[0]
    assert url == "http://tei:8080/rerank"
    assert body == {
        "query": "question",
        "texts": ["first", "second"],
        "model": "BAAI/bge-reranker-v2-m3",
        "truncate": True,
    }


def test_tei_accepts_a_results_wrapper() -> None:
    client = FakeHttpClient(httpx.Response(200, json={"results": [{"index": 0, "score": 0.4}]}))

    assert asyncio.run(_tei(client).score("q", ["only"])) == [0.4]


def test_tei_server_error_is_transient() -> None:
    client = FakeHttpClient(httpx.Response(503))

    with pytest.raises(TransientError):
        asyncio.run(_tei(client).score("q", ["p"]))


def test_tei_client_error_is_permanent() -> None:
    client = FakeHttpClient(httpx.Response(400))

    with pytest.raises(PermanentError) as raised:
        asyncio.run(_tei(client).score("q", ["p"]))

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_tei_timeout_is_transient() -> None:
    class TimeoutHttpClient:
        async def post(
            self,
            url: str,
            *,
            json: dict[str, Any],
            headers: dict[str, str] | None = None,
        ) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=httpx.Request("POST", url))

    repository = TeiRerankRepository(
        "http://tei:8080",
        model="BAAI/bge-reranker-v2-m3",
        timeout_seconds=2.0,
        http_client=TimeoutHttpClient(),  # type: ignore[arg-type]
    )

    with pytest.raises(TransientError):
        asyncio.run(repository.score("q", ["p"]))


def test_tei_malformed_response_is_transient() -> None:
    client = FakeHttpClient(httpx.Response(200, json={"unexpected": True}))

    with pytest.raises(TransientError):
        asyncio.run(_tei(client).score("q", ["p"]))


def test_build_rerank_repository_selects_the_profile_adapter() -> None:
    assert build_rerank_repository(_settings(rerank_provider="none")) is None
    assert isinstance(build_rerank_repository(_settings()), TeiRerankRepository)
    bedrock = build_rerank_repository(_settings(rerank_provider="bedrock"))
    assert isinstance(bedrock, BedrockRerankRepository)


def test_build_rerank_repository_requires_a_tei_url() -> None:
    with pytest.raises(PermanentError) as raised:
        build_rerank_repository(_settings(rerank_url=""))

    assert raised.value.code is ErrorCode.CONFIGURATION


def _rewriter(
    client: FakeHttpClient,
    *,
    in_per_1k: float = 0.0,
    out_per_1k: float = 0.0,
) -> OpenAiQueryRewriter:
    return OpenAiQueryRewriter(
        base_url="http://llm:11434/v1",
        model="model",
        timeout_seconds=5.0,
        in_per_1k=in_per_1k,
        out_per_1k=out_per_1k,
        http_client=client,  # type: ignore[arg-type]
    )


def test_the_rewriter_posts_a_non_streaming_chat_completion() -> None:
    client = FakeHttpClient(
        httpx.Response(200, json={"choices": [{"message": {"content": "rewritten"}}]})
    )

    rewritten = asyncio.run(_rewriter(client).rewrite("show me the deadline"))

    assert rewritten.text == "rewritten"
    assert rewritten.usage.reported is False
    assert rewritten.usage.tokens_in > 0
    assert rewritten.usage.tokens_out > 0
    url, body, headers = client.calls[0]
    assert url == "http://llm:11434/v1/chat/completions"
    assert body["stream"] is False
    assert body["model"] == "model"
    assert headers == {"Content-Type": "application/json"}


def test_the_rewriter_records_provider_usage_and_cost() -> None:
    client = FakeHttpClient(
        httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "rewritten"}}],
                "usage": {"prompt_tokens": 21, "completion_tokens": 5},
            },
        )
    )

    rewritten = asyncio.run(_rewriter(client, in_per_1k=1.0, out_per_1k=2.0).rewrite("question"))

    assert rewritten.usage.reported is True
    assert rewritten.usage.tokens_in == 21
    assert rewritten.usage.tokens_out == 5
    assert rewritten.usage.cost_usd == pytest.approx(0.031)


def test_the_rewriter_server_error_is_transient() -> None:
    client = FakeHttpClient(httpx.Response(503))

    with pytest.raises(TransientError):
        asyncio.run(_rewriter(client).rewrite("q"))


def test_the_rewriter_malformed_response_is_transient() -> None:
    client = FakeHttpClient(httpx.Response(200, json={"choices": []}))

    with pytest.raises(TransientError):
        asyncio.run(_rewriter(client).rewrite("q"))


def test_build_query_rewriter_requires_a_provider_and_a_base_url() -> None:
    assert (
        build_query_rewriter(_settings(rerank_provider="none", llm_base_url="http://llm/v1"))
        is None
    )
    assert build_query_rewriter(_settings(rerank_provider="tei", llm_base_url="")) is None
    assert isinstance(
        build_query_rewriter(_settings(rerank_provider="tei", llm_base_url="http://llm/v1")),
        OpenAiQueryRewriter,
    )


def test_build_query_rewriter_uses_the_secret_provider_when_configured() -> None:
    rewriter = build_query_rewriter(
        _settings(
            rerank_provider="tei",
            llm_base_url="http://llm/v1",
            llm_secret_arn="arn:aws:secretsmanager:eu-central-1:1:secret:llm",
        )
    )

    assert isinstance(rewriter, OpenAiQueryRewriter)
    assert rewriter._api_key is None
    assert rewriter._api_key_provider is not None
