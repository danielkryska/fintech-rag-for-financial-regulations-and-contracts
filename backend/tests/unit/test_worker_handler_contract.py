from __future__ import annotations

import asyncio
import importlib
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from rag.commons.errors import ErrorCode, PermanentError, TransientError

WORKERS = [
    ("rag.answer_worker.main", "worker"),
    ("rag.context_builder.main", "worker"),
    ("rag.embedding_worker.main", "service"),
    ("rag.indexing_coordinator.main", "coordinator"),
    ("rag.index_writer.main", "service"),
    ("rag.orchestrator.main", "orchestrator"),
    ("rag.pdf_worker.main", "worker"),
    ("rag.pii_hydration.main", "worker"),
    ("rag.pii_worker.main", "worker"),
    ("rag.query_prep.main", "worker"),
    ("rag.retrieve_rerank.main", "worker"),
    ("rag.temp_reg_worker.main", "worker"),
]

_SQS_EVENT = {
    "Records": [
        {
            "messageId": "m-0",
            "receiptHandle": "rh-0",
            "body": "{}",
            "attributes": {"ApproximateReceiveCount": "1"},
            "messageAttributes": {"Authorization": {"stringValue": "Bearer obo-token"}},
        }
    ]
}


@dataclass
class FakeWorker:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def handle_message(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


def _handle_for(module_path: str) -> Any:
    return importlib.import_module(module_path)._handle


def _run(module_path: str, attribute: str, fake: FakeWorker, event: dict[str, Any]) -> Any:
    application = SimpleNamespace(**{attribute: fake})
    return asyncio.run(_handle_for(module_path)(event, application))


@pytest.mark.parametrize(("module_path", "attribute"), WORKERS)
def test_every_queue_worker_maps_failures_to_the_sqs_contract(
    module_path: str, attribute: str
) -> None:
    transient = FakeWorker(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))
    assert _run(module_path, attribute, transient, _SQS_EVENT) == {
        "batchItemFailures": [{"itemIdentifier": "m-0"}]
    }, f"{module_path}: a transient failure must be a batch item failure"

    permanent = FakeWorker(error=PermanentError(ErrorCode.VALIDATION_FAILED, "bad"))
    assert _run(module_path, attribute, permanent, _SQS_EVENT) == {}, (
        f"{module_path}: a permanent failure must be acknowledged"
    )

    unexpected = FakeWorker(error=RuntimeError("boom"))
    assert _run(module_path, attribute, unexpected, _SQS_EVENT) == {
        "batchItemFailures": [{"itemIdentifier": "m-0"}]
    }, f"{module_path}: an unexpected failure must be retried"

    ignored = FakeWorker()
    assert _run(module_path, attribute, ignored, {"detail": {}}) == {}, (
        f"{module_path}: a non-SQS event must be ignored"
    )
    assert ignored.messages == []

    skipped = FakeWorker()
    assert _run(module_path, attribute, skipped, {"Records": ["not-a-record"]}) == {}, (
        f"{module_path}: a non-mapping record must be skipped"
    )
    assert skipped.messages == []
