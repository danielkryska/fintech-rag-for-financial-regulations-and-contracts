from __future__ import annotations

import asyncio
import io
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from hydration_fakes import MSG_ID, make_query_message

from rag.commons.telemetry import JsonFormatter
from rag.pii_hydration.app import Application
from rag.pii_hydration.main import _handle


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
    return make_query_message(**overrides).model_dump_json(by_alias=True)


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


def _json_log_for(event: dict[str, Any]) -> dict[str, Any]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("rag.pii_hydration.main")
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        asyncio.run(_handle(event, _application(FakeWorker())))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
    return json.loads(stream.getvalue().strip().splitlines()[-1])


def test_logs_carry_ids_and_never_the_question() -> None:
    payload = _json_log_for(_sqs_event(_body()))

    assert payload["stage"] == "pii-hydration"
    assert payload["msgId"] == MSG_ID
    assert payload["tenant"] == "acme"
    assert "question" not in payload
    assert "Jan Kowalski" not in json.dumps(payload)
