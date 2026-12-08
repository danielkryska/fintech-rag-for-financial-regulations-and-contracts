from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from embedding_fakes import DOC_ID, job_body, make_job

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.embedding_worker.app import Application
from rag.embedding_worker.main import _handle, _message_log_fields


@dataclass
class FakeService:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def handle_message(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


def _application(service: FakeService) -> Application:
    return Application(service=service)  # type: ignore[arg-type]


def _sqs_event(*bodies: str) -> dict[str, Any]:
    return {
        "Records": [
            {
                "messageId": f"m-{index}",
                "receiptHandle": f"rh-{index}",
                "body": body,
                "attributes": {"ApproximateReceiveCount": "1"},
                "messageAttributes": {},
            }
            for index, body in enumerate(bodies)
        ]
    }


def test_a_successful_job_is_acknowledged() -> None:
    service = FakeService()

    response = asyncio.run(_handle(_sqs_event(job_body()), _application(service)))

    assert response == {}
    assert len(service.messages) == 1


def test_a_transient_failure_is_reported_as_a_batch_item_failure() -> None:
    service = FakeService(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "model"))

    response = asyncio.run(_handle(_sqs_event(job_body()), _application(service)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_a_permanent_failure_is_acknowledged() -> None:
    service = FakeService(error=PermanentError(ErrorCode.VALIDATION_FAILED, "bad"))

    response = asyncio.run(_handle(_sqs_event(job_body()), _application(service)))

    assert response == {}


def test_an_unexpected_failure_is_retried() -> None:
    service = FakeService(error=RuntimeError("boom"))

    response = asyncio.run(_handle(_sqs_event(job_body()), _application(service)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_a_non_sqs_event_is_ignored() -> None:
    service = FakeService()

    response = asyncio.run(_handle({"detail": {}}, _application(service)))

    assert response == {}
    assert service.messages == []


def test_non_mapping_records_are_skipped() -> None:
    service = FakeService()

    response = asyncio.run(_handle({"Records": ["not-a-record"]}, _application(service)))

    assert response == {}
    assert service.messages == []


def test_log_fields_carry_the_document_identity_and_stage() -> None:
    fields = _message_log_fields(
        IncomingMessage(message_id="m", receipt_handle="r", body=job_body())
    )

    assert fields == {"docId": DOC_ID, "tenant": "acme", "stage": "embedding", "version": 1}


def test_log_fields_fall_back_to_the_stage_for_a_malformed_body() -> None:
    fields = _message_log_fields(
        IncomingMessage(message_id="m", receipt_handle="r", body="not-json")
    )

    assert fields == {"stage": "embedding"}


def test_a_body_with_unknown_fields_is_never_logged(caplog: Any) -> None:
    sentinel = "PII-SENTINEL-DO-NOT-LOG"
    payload = make_job()
    payload["unexpected"] = sentinel
    service = FakeService(error=PermanentError(ErrorCode.VALIDATION_FAILED, "bad"))

    with caplog.at_level("INFO"):
        asyncio.run(
            _handle(_sqs_event(json.dumps(payload)), _application(service)),
        )

    assert sentinel not in caplog.text
