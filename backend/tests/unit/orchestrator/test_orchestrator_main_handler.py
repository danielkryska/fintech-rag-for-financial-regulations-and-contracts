from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.orchestrator.app import Application
from rag.orchestrator.main import _handle


@dataclass
class FakeOrchestrator:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def handle_message(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


def _application(orchestrator: FakeOrchestrator) -> Application:
    return Application(orchestrator=orchestrator)  # type: ignore[arg-type]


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


def _body(doc_id: str = "doc-1") -> str:
    return json.dumps(
        {
            "docId": doc_id,
            "version": 1,
            "step": "EXTRACT",
            "outcome": "succeeded",
            "reasonCode": None,
            "outputKey": None,
        }
    )


def test_successful_batch_is_acknowledged() -> None:
    orchestrator = FakeOrchestrator()

    response = asyncio.run(_handle(_sqs_event(_body()), _application(orchestrator)))

    assert response == {}
    assert len(orchestrator.messages) == 1
    assert orchestrator.messages[0].message_id == "m-0"


def test_transient_failure_is_reported_as_a_batch_item_failure() -> None:
    orchestrator = FakeOrchestrator(
        error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "dynamodb down")
    )

    response = asyncio.run(_handle(_sqs_event(_body()), _application(orchestrator)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_permanent_failure_is_acknowledged_so_the_redrive_policy_applies() -> None:
    orchestrator = FakeOrchestrator(
        error=PermanentError(ErrorCode.VALIDATION_FAILED, "bad message")
    )

    response = asyncio.run(_handle(_sqs_event(_body()), _application(orchestrator)))

    assert response == {}


def test_unexpected_failure_is_retried() -> None:
    orchestrator = FakeOrchestrator(error=RuntimeError("boom"))

    response = asyncio.run(_handle(_sqs_event(_body()), _application(orchestrator)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_a_non_sqs_event_is_ignored() -> None:
    orchestrator = FakeOrchestrator()

    response = asyncio.run(_handle({"detail": {}}, _application(orchestrator)))

    assert response == {}
    assert orchestrator.messages == []


def test_non_mapping_records_are_skipped() -> None:
    orchestrator = FakeOrchestrator()
    event = {"Records": ["not-a-record"]}

    response = asyncio.run(_handle(event, _application(orchestrator)))

    assert response == {}
    assert orchestrator.messages == []
