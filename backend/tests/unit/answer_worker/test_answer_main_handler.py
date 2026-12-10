from __future__ import annotations

import asyncio
import io
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from answer_fakes import MSG_ID, make_ready

from rag.answer_worker.app import Application
from rag.answer_worker.main import _handle
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.telemetry import JsonFormatter


@dataclass
class FakeWorker:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def handle_message(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


def _application(worker: FakeWorker) -> Application:
    return Application(worker=worker)  # type: ignore[arg-type]


def _body(**overrides: Any) -> str:
    return make_ready(**overrides).model_dump_json(by_alias=True)


def _sqs_event(*bodies: str) -> dict[str, Any]:
    return {
        "Records": [
            {
                "messageId": f"m-{index}",
                "receiptHandle": f"rh-{index}",
                "body": body,
                "attributes": {"ApproximateReceiveCount": "1"},
                "messageAttributes": {"Authorization": {"stringValue": "Bearer obo-token"}},
            }
            for index, body in enumerate(bodies)
        ]
    }


def test_successful_batch_is_acknowledged() -> None:
    worker = FakeWorker()

    response = asyncio.run(_handle(_sqs_event(_body()), _application(worker)))

    assert response == {}
    assert len(worker.messages) == 1


def test_transient_failure_is_reported_as_a_batch_item_failure() -> None:
    worker = FakeWorker(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))

    response = asyncio.run(_handle(_sqs_event(_body()), _application(worker)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_permanent_failure_is_acknowledged() -> None:
    worker = FakeWorker(error=PermanentError(ErrorCode.VALIDATION_FAILED, "bad message"))

    response = asyncio.run(_handle(_sqs_event(_body()), _application(worker)))

    assert response == {}


def test_unexpected_failure_is_retried() -> None:
    worker = FakeWorker(error=RuntimeError("boom"))

    response = asyncio.run(_handle(_sqs_event(_body()), _application(worker)))

    assert response == {"batchItemFailures": [{"itemIdentifier": "m-0"}]}


def test_a_non_sqs_event_is_ignored() -> None:
    worker = FakeWorker()

    response = asyncio.run(_handle({"detail": {}}, _application(worker)))

    assert response == {}
    assert worker.messages == []


def test_non_mapping_records_are_skipped() -> None:
    worker = FakeWorker()

    response = asyncio.run(_handle({"Records": ["not-a-record"]}, _application(worker)))

    assert response == {}
    assert worker.messages == []


def _json_log_for(event: dict[str, Any], worker: FakeWorker | None = None) -> dict[str, Any]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("rag.answer_worker.main")
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        asyncio.run(_handle(event, _application(worker or FakeWorker())))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
    return json.loads(stream.getvalue().strip().splitlines()[-1])


def test_logs_carry_ids_and_never_the_prompt_or_answer() -> None:
    payload = _json_log_for(_sqs_event(_body()))

    assert payload["stage"] == "answer"
    assert payload["msgId"] == MSG_ID
    assert payload["tenant"] == "acme"
    assert "prompt" not in payload
    assert "liable" not in json.dumps(payload)


def test_an_unexpected_failure_logs_a_safe_stack_without_the_message() -> None:
    secret = "secret prompt <Person_17>"
    worker = FakeWorker(error=RuntimeError(secret))

    payload = _json_log_for(_sqs_event(_body()), worker)
    rendered = json.dumps(payload)

    assert payload["error"] == "RuntimeError"
    assert "test_answer_main_handler" in payload["stack"]
    assert "INTERNAL" in payload["message"]
    assert payload["msgId"] == MSG_ID
    assert "secret" not in rendered
    assert "<Person_17>" not in rendered
