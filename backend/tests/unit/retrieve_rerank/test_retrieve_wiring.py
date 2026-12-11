from __future__ import annotations

import asyncio

import pytest
from retrieve_fakes import FakeEmbedder, FakeSearch, make_claims

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.retrieve_rerank import app as app_module
from rag.retrieve_rerank.app import build_application
from rag.retrieve_rerank.business.service import RetrievalService


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "opensearch_url": "http://localhost:9200",
        "audit_bucket": "rag-audit-test",
        "context_builder_queue_url": (
            "http://localhost:4566/000000000000/rag-context-builder.fifo"
        ),
        "aws_endpoint_url": "http://localhost:4566",
        "retrieve_audience": "rag-retrieve",
        "context_builder_audience": "rag-context-builder",
        "retrieve_top_n": 3,
        "entity_boost": 0.02,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_retrieval_worker() -> None:
    application = build_application(
        _settings(),
        search=FakeSearch(),  # type: ignore[arg-type]
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
    )

    assert isinstance(application.worker, RetrievalService)


def test_the_top_n_and_entity_boost_are_injected() -> None:
    application = build_application(
        _settings(),
        search=FakeSearch(),  # type: ignore[arg-type]
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
    )

    assert application.worker._top_n == 3
    assert application.worker._entity_boost == 0.02


def test_the_dense_only_debug_flag_is_injected() -> None:
    application = build_application(
        _settings(retrieval_dense_only=True),
        search=FakeSearch(),  # type: ignore[arg-type]
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
    )

    assert application.worker._dense_only is True


def test_a_missing_opensearch_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(opensearch_url=""))

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_build_application_binds_the_hop_audiences(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingAuth:
        def __init__(self, settings: Settings) -> None:
            self._settings = settings

        async def verify_async(
            self,
            token: str,
            *,
            audience: str,
            require_azp: bool = True,
        ):
            calls.append(("verify", audience))
            return make_claims()

        async def exchange_token(
            self,
            subject_token: str,
            *,
            audience: str,
            scope: str | None = None,
        ) -> str:
            calls.append(("exchange", audience))
            return "context-token"

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    application = build_application(
        _settings(
            retrieve_audience="rag-retrieve-test",
            context_builder_audience="rag-context-builder-test",
        ),
        search=FakeSearch(),  # type: ignore[arg-type]
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
    )

    asyncio.run(application.worker._verify_token("obo-token"))
    asyncio.run(application.worker._exchange_token("obo-token"))

    assert calls == [
        ("verify", "rag-retrieve-test"),
        ("exchange", "rag-context-builder-test"),
    ]
