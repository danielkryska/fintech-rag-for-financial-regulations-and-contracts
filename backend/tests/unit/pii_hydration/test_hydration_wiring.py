from __future__ import annotations

import asyncio

import pytest
from hydration_fakes import FakeRegistry, make_claims

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.pii_hydration import app as app_module
from rag.pii_hydration.app import build_application
from rag.pii_hydration.business.pii_hydration import PiiHydrationService


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "ner_url": "http://ner-service:8000",
        "pii_key_alias": "alias/rag-pii-map-test",
        "pii_map_table": "rag-pii-map-test",
        "audit_bucket": "rag-audit-test",
        "query_prep_queue_url": "http://localhost:4566/000000000000/rag-query-prep.fifo",
        "aws_endpoint_url": "http://localhost:4566",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_hydration_worker() -> None:
    application = build_application(_settings(), registry=FakeRegistry())

    assert isinstance(application.worker, PiiHydrationService)


def test_a_missing_ner_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(ner_url=""), registry=FakeRegistry())

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_missing_pii_key_alias_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(pii_key_alias=""), registry=FakeRegistry())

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
            return "query-prep-token"

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    application = build_application(
        _settings(
            pii_hydration_audience="rag-pii-hydration-test",
            query_prep_audience="rag-query-prep-test",
        ),
        registry=FakeRegistry(),
    )

    asyncio.run(application.worker._verify_token("obo-token"))
    asyncio.run(application.worker._exchange_token("obo-token"))

    assert calls == [
        ("verify", "rag-pii-hydration-test"),
        ("exchange", "rag-query-prep-test"),
    ]
