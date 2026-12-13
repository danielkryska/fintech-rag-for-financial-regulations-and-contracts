from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from pdf_worker_fakes import job_body

from rag.pdf_worker.app import Application
from rag.pdf_worker.main import _handle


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


def test_successful_batch_is_acknowledged() -> None:
    worker = FakeWorker()

    response = asyncio.run(_handle(_sqs_event(job_body()), _application(worker)))

    assert response == {}
    assert len(worker.messages) == 1
    assert worker.messages[0].message_id == "m-0"
