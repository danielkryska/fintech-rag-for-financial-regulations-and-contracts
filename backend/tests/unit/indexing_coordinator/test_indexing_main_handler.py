from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from indexing_fakes import DOC_ID, make_event

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.indexing_coordinator.app import Application
from rag.indexing_coordinator.main import _handle, _message_log_fields


@dataclass
class FakeCoordinator:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def handle_message(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


def _application(coordinator: FakeCoordinator) -> Application:
    return Application(coordinator=coordinator)  # type: ignore[arg-type]


def _event(*, envelope: bool = True) -> dict[str, Any]:
    detail = json.loads(make_event().model_dump_json(by_alias=True))
    body = (
        json.dumps(
            {
                "source": "rag.ingestion",
                "detail-type": "FileProcessed",
                "detail": detail,
            }
        )
        if envelope
        else json.dumps(detail)
    )
    return _sqs_event(body)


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


def test_a_successful_event_is_acknowledged() -> None:
    coordinator = FakeCoordinator()

    response = asyncio.run(_handle(_event(), _application(coordinator)))

    assert response == {}
    assert len(coordinator.messages) == 1


def test_a_transient_failure_is_reported_as_a_batch_item_failure() -> None:
    coordinator = FakeCoordinator(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3 down"))

    response = asyncio.run(_handle(_event(), _application(coordinator)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_a_permanent_failure_is_acknowledged() -> None:
    coordinator = FakeCoordinator(error=PermanentError(ErrorCode.VALIDATION_FAILED, "bad"))

    response = asyncio.run(_handle(_event(), _application(coordinator)))

    assert response == {}


def test_an_unexpected_failure_is_retried() -> None:
    coordinator = FakeCoordinator(error=RuntimeError("boom"))

    response = asyncio.run(_handle(_event(), _application(coordinator)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_a_non_sqs_event_is_ignored() -> None:
    coordinator = FakeCoordinator()

    response = asyncio.run(_handle({"detail": {}}, _application(coordinator)))

    assert response == {}
    assert coordinator.messages == []


def test_non_mapping_records_are_skipped() -> None:
    coordinator = FakeCoordinator()

    response = asyncio.run(_handle({"Records": ["not-a-record"]}, _application(coordinator)))

    assert response == {}
    assert coordinator.messages == []


def test_log_fields_carry_the_document_identity_and_stage() -> None:
    body = _event()["Records"][0]["body"]

    fields = _message_log_fields(IncomingMessage(message_id="m", receipt_handle="r", body=body))

    assert fields == {
        "docId": DOC_ID,
        "tenant": "acme",
        "stage": "indexing",
        "version": 1,
    }


def test_log_fields_fall_back_to_the_stage_for_a_malformed_body() -> None:
    fields = _message_log_fields(
        IncomingMessage(message_id="m", receipt_handle="r", body="not-json")
    )

    assert fields == {"stage": "indexing"}


def test_the_event_body_is_never_logged(caplog: Any) -> None:
    sentinel = "PII-SENTINEL-DO-NOT-LOG"
    body = json.dumps(
        {
            "source": "rag.ingestion",
            "detail-type": "FileProcessed",
            "question": sentinel,
            "detail": json.loads(make_event().model_dump_json(by_alias=True)),
        }
    )
    coordinator = FakeCoordinator()

    with caplog.at_level(logging.INFO):
        asyncio.run(_handle(_sqs_event(body), _application(coordinator)))

    assert sentinel not in caplog.text
    assert len(coordinator.messages) == 1
