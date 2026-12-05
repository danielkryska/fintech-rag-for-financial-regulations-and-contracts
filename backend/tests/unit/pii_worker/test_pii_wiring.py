from __future__ import annotations

import pytest
from pii_fakes import FakeEntityRegistry

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.pii_worker.app import build_application
from rag.pii_worker.business.redaction import PiiRedactionWorker


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "temp_chunks_bucket": "rag-temp-chunks-test",
        "orchestrator_queue_url": "http://localhost:4566/000000000000/rag-orchestrator.fifo",
        "aws_endpoint_url": "http://localhost:4566",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_redaction_worker() -> None:
    application = build_application(_settings(ner_url="http://ner-service:8000"))

    assert isinstance(application.worker, PiiRedactionWorker)


def test_build_application_accepts_an_injected_registry() -> None:
    application = build_application(
        _settings(ner_url="http://ner-service:8000"),
        registry=FakeEntityRegistry(),
    )

    assert isinstance(application.worker, PiiRedactionWorker)


def test_a_missing_ner_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as caught:
        build_application(_settings())

    assert caught.value.code is ErrorCode.CONFIGURATION
