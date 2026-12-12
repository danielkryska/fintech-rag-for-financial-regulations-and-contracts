from __future__ import annotations

import asyncio

import pytest
from query_prep_fakes import FakeGlossary, FixedClassifier, make_claims

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.query_prep import app as app_module
from rag.query_prep.app import build_application
from rag.query_prep.business.service import QueryPreparationService
from rag.query_prep.repositories.risk_model import OnnxRiskClassifier


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "audit_bucket": "rag-audit-test",
        "retrieve_queue_url": "http://localhost:4566/000000000000/rag-retrieve.fifo",
        "aws_endpoint_url": "http://localhost:4566",
        "query_prep_audience": "rag-query-prep",
        "retrieve_audience": "rag-retrieve",
        "query_prep_tier_threshold": 0.7,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_query_preparation_worker() -> None:
    application = build_application(_settings())

    assert isinstance(application.worker, QueryPreparationService)


def test_the_classifier_hook_and_threshold_are_injected() -> None:
    classifier = FixedClassifier("low", 0.9)

    application = build_application(_settings(), classifier=classifier)

    assert application.worker._classifier is classifier
    assert application.worker._threshold == 0.7


def test_an_empty_classifier_bucket_still_builds_the_risk_classifier() -> None:
    application = build_application(_settings(classifier_model_bucket=""))

    assert isinstance(application.worker._classifier, OnnxRiskClassifier)


def test_the_glossary_loader_is_injected() -> None:
    glossary = FakeGlossary({"LCR": "Liquidity Coverage Ratio"})

    application = build_application(
        _settings(glossary_table="rag-glossary-test", glossary_version=2),
        glossary=glossary,
    )

    assert application.worker._load_glossary is glossary


def test_missing_audiences_fail_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(retrieve_audience=""))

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
            return "retrieve-token"

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    application = build_application(
        _settings(
            query_prep_audience="rag-query-prep-test",
            retrieve_audience="rag-retrieve-test",
        )
    )

    asyncio.run(application.worker._verify_token("obo-token"))
    asyncio.run(application.worker._exchange_token("obo-token"))

    assert calls == [
        ("verify", "rag-query-prep-test"),
        ("exchange", "rag-retrieve-test"),
    ]
