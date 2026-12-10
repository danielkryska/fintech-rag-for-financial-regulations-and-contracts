from __future__ import annotations

import asyncio

import pytest
from context_fakes import FakeChunks, FakePii, WordCounter, make_claims

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.context_builder import app as app_module
from rag.context_builder.app import build_application
from rag.context_builder.business.service import ContextBuilderService


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "chunks_table": "rag-chunks",
        "pii_map_table": "rag-pii-map",
        "pii_key_alias": "alias/rag-pii-map-test",
        "audit_bucket": "rag-audit-test",
        "answer_queue_url": "http://localhost:4566/000000000000/rag-answer.fifo",
        "aws_endpoint_url": "http://localhost:4566",
        "context_builder_audience": "rag-context-builder",
        "answer_audience": "rag-answer",
        "prompt_budget_tokens": 5_000,
        "private_tenant": False,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_context_builder() -> None:
    application = build_application(
        _settings(),
        chunks=FakeChunks(),  # type: ignore[arg-type]
        pii=FakePii(),  # type: ignore[arg-type]
        token_counter=WordCounter(),
    )

    assert isinstance(application.worker, ContextBuilderService)


def test_the_budget_and_private_tenant_are_injected() -> None:
    application = build_application(
        _settings(private_tenant=True),
        chunks=FakeChunks(),  # type: ignore[arg-type]
        pii=FakePii(),  # type: ignore[arg-type]
        token_counter=WordCounter(),
    )

    assert application.worker._total_budget == 5_000
    assert application.worker._private_tenant is True


def test_missing_registry_configuration_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(pii_key_alias=""))

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_missing_chunk_table_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(chunks_table=""))

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_missing_audiences_fail_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(answer_audience=""))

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
            return "answer-token"

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    application = build_application(
        _settings(
            context_builder_audience="rag-context-builder-test",
            answer_audience="rag-answer-test",
        ),
        chunks=FakeChunks(),  # type: ignore[arg-type]
        pii=FakePii(),  # type: ignore[arg-type]
        token_counter=WordCounter(),
    )

    asyncio.run(application.worker._verify_token("obo-token"))
    asyncio.run(application.worker._exchange_token("obo-token"))

    assert calls == [
        ("verify", "rag-context-builder-test"),
        ("exchange", "rag-answer-test"),
    ]
