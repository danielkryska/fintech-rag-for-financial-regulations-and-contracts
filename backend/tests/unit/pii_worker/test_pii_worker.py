from __future__ import annotations

import asyncio

import pytest
from pii_fakes import FakeArtifactStore, FakeQueue, chunk_artifact, job_body, message

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import ProcessingStep, StepDone
from rag.pii_worker.business.worker import (
    PII_STAGE_UNSUPPORTED,
    PiiPassThroughWorker,
    pii_object_key,
)
from rag.pii_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.pii_worker.uow import PiiWorkerUnitOfWork

SOURCE_KEY = "extract/doc-1/1/chunks.json"
OUTPUT_KEY = "pii/doc-1/1/chunks.json"


def _worker(
    store: FakeArtifactStore,
    queue: FakeQueue,
    *,
    stage: str = "passthrough",
) -> PiiPassThroughWorker:
    return PiiPassThroughWorker(
        store,
        lambda: PiiWorkerUnitOfWork(store, queue),
        stage=stage,
    )


def _step_done(queue: FakeQueue) -> StepDone:
    assert len(queue.messages) == 1
    body = queue.messages[0].body
    assert isinstance(body, StepDone)
    return body


def test_success_copies_the_artifact_and_emits_step_done() -> None:
    data = chunk_artifact()
    store = FakeArtifactStore({SOURCE_KEY: data})
    queue = FakeQueue()

    asyncio.run(_worker(store, queue).handle_message(message(job_body())))

    assert store.gets == [SOURCE_KEY]
    assert store.puts == {OUTPUT_KEY: data}
    outgoing = queue.messages[0]
    assert outgoing.queue == ORCHESTRATOR_QUEUE
    assert outgoing.group_id == "doc-1"
    assert outgoing.dedup_id == "doc-1:v1:REDACT:attempt:1"
    assert outgoing.attributes["Authorization"] == "Bearer ingest-token"
    event = _step_done(queue)
    assert event.step is ProcessingStep.REDACT
    assert event.outcome == "succeeded"
    assert event.reasonCode is None
    assert event.outputKey == OUTPUT_KEY


def test_pass_through_preserves_every_byte() -> None:
    data = chunk_artifact()
    store = FakeArtifactStore({SOURCE_KEY: data})

    asyncio.run(_worker(store, FakeQueue()).handle_message(message(job_body())))

    assert store.puts[OUTPUT_KEY] == data


def test_an_existing_output_makes_a_redelivery_a_no_op() -> None:
    store = FakeArtifactStore({SOURCE_KEY: chunk_artifact(), OUTPUT_KEY: b"already"})
    queue = FakeQueue()

    asyncio.run(_worker(store, queue).handle_message(message(job_body())))

    assert store.gets == []
    assert store.puts == {}
    event = _step_done(queue)
    assert event.outcome == "succeeded"
    assert event.outputKey == OUTPUT_KEY


def test_a_missing_source_reports_object_missing() -> None:
    store = FakeArtifactStore()
    queue = FakeQueue()

    asyncio.run(_worker(store, queue).handle_message(message(job_body())))

    assert store.puts == {}
    assert _step_done(queue).reasonCode == "OBJECT_MISSING"
    assert _step_done(queue).outputKey is None


@pytest.mark.parametrize("stage", ["unset", "presidio"])
def test_an_unconfigured_stage_fails_closed(stage: str) -> None:
    store = FakeArtifactStore({SOURCE_KEY: chunk_artifact()})
    queue = FakeQueue()

    asyncio.run(_worker(store, queue, stage=stage).handle_message(message(job_body())))

    assert store.gets == []
    assert store.puts == {}
    event = _step_done(queue)
    assert event.outcome == "failed"
    assert event.reasonCode == PII_STAGE_UNSUPPORTED


def test_a_non_redaction_job_is_rejected() -> None:
    store = FakeArtifactStore()
    worker = _worker(store, FakeQueue())

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body(step="EXTRACT"))))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_transient_store_failure_propagates_without_a_message() -> None:
    store = FakeArtifactStore(
        {SOURCE_KEY: chunk_artifact()},
        put_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"),
    )
    queue = FakeQueue()

    with pytest.raises(TransientError):
        asyncio.run(_worker(store, queue).handle_message(message(job_body())))

    assert queue.messages == []


def test_transient_source_failure_propagates() -> None:
    store = FakeArtifactStore(
        get_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"),
    )

    with pytest.raises(TransientError):
        asyncio.run(_worker(store, FakeQueue()).handle_message(message(job_body())))


def test_a_permanent_source_failure_that_is_not_missing_propagates() -> None:
    store = FakeArtifactStore(get_error=PermanentError(ErrorCode.VALIDATION_FAILED, "unexpected"))
    queue = FakeQueue()

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_worker(store, queue).handle_message(message(job_body())))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_step_done_dedup_id_changes_with_the_attempt() -> None:
    store = FakeArtifactStore({SOURCE_KEY: chunk_artifact(), OUTPUT_KEY: b"already"})
    queue = FakeQueue()
    worker = _worker(store, queue)

    asyncio.run(worker.handle_message(message(job_body(attempt=1))))
    asyncio.run(worker.handle_message(message(job_body(attempt=2))))

    assert [sent.dedup_id for sent in queue.messages] == [
        "doc-1:v1:REDACT:attempt:1",
        "doc-1:v1:REDACT:attempt:2",
    ]


def test_pii_object_key_follows_the_pipeline_convention() -> None:
    assert pii_object_key("doc-42", 3) == "pii/doc-42/3/chunks.json"
