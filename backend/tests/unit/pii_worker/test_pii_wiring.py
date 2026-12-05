from __future__ import annotations

import pytest
from pii_fakes import FakeEntityRegistry

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.pii_worker.app import build_application
from rag.pii_worker.business.redaction import PiiRedactionWorker
from rag.pii_worker.business.worker import PiiPassThroughWorker


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "temp_chunks_bucket": "rag-temp-chunks-test",
        "orchestrator_queue_url": "http://localhost:4566/000000000000/rag-orchestrator.fifo",
        "aws_endpoint_url": "http://localhost:4566",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_pass_through_worker() -> None:
    application = build_application(_settings(pii_stage="passthrough"))

    assert isinstance(application.worker, PiiPassThroughWorker)


def test_build_application_wires_the_redaction_worker() -> None:
    application = build_application(
        _settings(pii_stage="redact", ner_url="http://ner-service:8000"),
        registry=FakeEntityRegistry(),
    )

    assert isinstance(application.worker, PiiRedactionWorker)


def test_redaction_without_a_registry_fails_closed() -> None:
    with pytest.raises(PermanentError) as caught:
        build_application(_settings(pii_stage="redact", ner_url="http://ner-service:8000"))

    assert caught.value.code is ErrorCode.CONFIGURATION


def test_redaction_without_a_ner_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as caught:
        build_application(_settings(pii_stage="redact"), registry=FakeEntityRegistry())

    assert caught.value.code is ErrorCode.CONFIGURATION


@pytest.mark.parametrize("stage", ["unset", "presidio"])
def test_an_unknown_stage_fails_closed(stage: str) -> None:
    with pytest.raises(PermanentError) as caught:
        build_application(_settings(pii_stage=stage))

    assert caught.value.code is ErrorCode.CONFIGURATION
