from __future__ import annotations

import asyncio

import pytest
from edge_fakes import FakeQuestions, FakeQuota, FakeStream, make_claims

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.edge_stream import app as app_module
from rag.edge_stream.app import build_application
from rag.edge_stream.business.service import EdgeStreamService


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "valkey_url": "redis://localhost:6379/0",
        "edge_audience": "rag-edge",
        "questions_table": "rag-questions-test",
        "quota_table": "rag-quota-test",
        "audit_bucket": "rag-audit-test",
        "edge_idle_timeout_seconds": 30,
        "edge_keepalive_seconds": 10,
        "stream_read_block_ms": 15_000,
        "cancel_ttl_seconds": 3_600,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _build(**overrides: object):
    return build_application(
        _settings(**overrides),
        questions=FakeQuestions(),  # type: ignore[arg-type]
        quota=FakeQuota(),  # type: ignore[arg-type]
        stream=FakeStream(),  # type: ignore[arg-type]
    )


def test_build_application_wires_the_edge_service() -> None:
    application = _build()

    assert isinstance(application.service, EdgeStreamService)
    assert application.service._idle_timeout == 30
    assert application.service._keepalive == 10
    assert application.service._block_ms == 15_000
    assert application.service._cancel_ttl == 3_600
    assert application.cors_allow_origin == "http://localhost:5173"


def test_an_empty_cors_origin_disables_cors() -> None:
    application = _build(cors_allow_origin="")

    assert application.cors_allow_origin is None


def test_a_missing_valkey_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        _build(valkey_url="")

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_missing_edge_audience_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        _build(edge_audience="")

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_build_application_binds_the_edge_audience(monkeypatch) -> None:
    calls: list[str] = []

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
            calls.append(audience)
            return make_claims()

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    application = _build(edge_audience="rag-edge-test")

    asyncio.run(application.service._verify_token("token"))

    assert calls == ["rag-edge-test"]
