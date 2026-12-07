from __future__ import annotations

import asyncio
import json

import pytest
from temp_reg_fakes import (
    CHUNKS_KEY,
    MANIFEST_KEY,
    SOURCE_KEY,
    FakeArtifacts,
    FakeAudit,
    FakeDocuments,
    FakeEvents,
    FakeQueue,
    FixedClock,
    chunks_payload,
    job_body,
    make_document,
    message,
)

from rag.commons.embedding_text import content_hash, embedding_content_hash
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import DocumentStatus, FileProcessedEvent, ProcessingStep, StepDone
from rag.temp_reg_worker.business.manifest import (
    build_manifest,
    manifest_bytes,
    parse_chunk_document,
    processed_chunks_key,
    processed_manifest_key,
    processed_prefix,
)
from rag.temp_reg_worker.business.worker import (
    CHUNKS_UNREADABLE_V1,
    DOCUMENT_METADATA_MISSING,
    OBJECT_MISSING,
    TempRegistrationWorker,
)
from rag.temp_reg_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.temp_reg_worker.uow import TempRegistrationUnitOfWork


def _worker(
    documents: FakeDocuments,
    artifacts: FakeArtifacts,
    audit: FakeAudit,
    events: FakeEvents,
    queue: FakeQueue,
) -> TempRegistrationWorker:
    return TempRegistrationWorker(
        documents,
        artifacts,
        audit,
        lambda: TempRegistrationUnitOfWork(artifacts, queue, events, audit),
        clock=FixedClock(),
    )


def _run(  # noqa: PLR0913 - a test fixture builder
    documents: FakeDocuments,
    artifacts: FakeArtifacts,
    audit: FakeAudit,
    events: FakeEvents,
    queue: FakeQueue,
    *,
    body: str | None = None,
) -> None:
    asyncio.run(
        _worker(documents, artifacts, audit, events, queue).handle_message(
            message(body or job_body())
        )
    )


def _step_done(queue: FakeQueue) -> StepDone:
    assert len(queue.messages) == 1
    body = queue.messages[0].body
    assert isinstance(body, StepDone)
    return body


def test_success_promotes_the_version() -> None:
    data = chunks_payload()
    documents = FakeDocuments([make_document()])
    artifacts = FakeArtifacts({SOURCE_KEY: data})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.gets == [SOURCE_KEY]
    assert artifacts.processed[CHUNKS_KEY] == data
    manifest = json.loads(artifacts.processed[MANIFEST_KEY])
    assert manifest == {
        "docId": "doc-1",
        "version": 1,
        "tenant": "acme",
        "aclGroups": ["/acme/geneva", "/acme/risk"],
        "docClass": "regulated",
        "chunkCount": 2,
        "contentHashes": {
            "0000000000000001": embedding_content_hash(
                ("1 Introduction",), "First child text.", None
            ),
            "0000000000000002": embedding_content_hash(
                ("1 Introduction",), "Second child text.", None
            ),
        },
    }
    assert documents.records[("doc-1", 1)].status is DocumentStatus.PROCESSED
    assert len(audit.entries) == 1
    assert audit.entries[0].stage == "promotion"
    assert audit.entries[0].counts == {"promoted": 1, "chunks": 2}
    assert len(events.events) == 1
    event = events.events[0]
    assert isinstance(event, FileProcessedEvent)
    assert event.manifestKey == MANIFEST_KEY
    assert event.chunkCount == 2
    assert event.processedAt == "2026-12-04T10:00:00Z"
    message = queue.messages[0]
    assert message.queue == ORCHESTRATOR_QUEUE
    assert message.group_id == "doc-1"
    assert message.dedup_id == "doc-1:v1:PROMOTE:attempt:1"
    assert message.attributes["Authorization"] == "Bearer ingest-token"
    done = _step_done(queue)
    assert done.step is ProcessingStep.PROMOTE
    assert done.outcome == "succeeded"
    assert done.outputKey == MANIFEST_KEY


def test_manifest_is_deterministic() -> None:
    document = make_document()

    first = manifest_bytes(build_manifest(document, parse_chunk_document(chunks_payload())))
    second = manifest_bytes(build_manifest(document, parse_chunk_document(chunks_payload())))

    assert first == second


def test_content_hash_normalises_unicode_and_whitespace() -> None:
    assert content_hash("Café   name") == content_hash("Café name")
    assert content_hash("a\tb\nc") == content_hash("a b c")
    assert content_hash("a b") != content_hash("a  b  c")


def test_content_hashes_cover_child_chunks_only() -> None:
    manifest = build_manifest(make_document(), parse_chunk_document(chunks_payload()))

    assert manifest["chunkCount"] == 2
    assert set(manifest["contentHashes"]) == {"0000000000000001", "0000000000000002"}


def test_a_missing_source_reports_object_missing() -> None:
    documents = FakeDocuments([make_document()])
    artifacts = FakeArtifacts()
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.processed == {}
    assert documents.marked == []
    assert audit.entries == []
    assert events.events == []
    assert _step_done(queue).reasonCode == OBJECT_MISSING


def test_unreadable_chunks_report_a_reason() -> None:
    documents = FakeDocuments([make_document()])
    artifacts = FakeArtifacts({SOURCE_KEY: b"not-json"})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.processed == {}
    assert documents.marked == []
    assert _step_done(queue).reasonCode == CHUNKS_UNREADABLE_V1


def test_a_chunk_artifact_for_another_version_is_rejected() -> None:
    documents = FakeDocuments([make_document()])
    artifacts = FakeArtifacts({SOURCE_KEY: chunks_payload(version=2)})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.processed == {}
    assert _step_done(queue).reasonCode == CHUNKS_UNREADABLE_V1


def test_an_inconsistent_chunk_count_is_rejected() -> None:
    documents = FakeDocuments([make_document()])
    artifacts = FakeArtifacts({SOURCE_KEY: chunks_payload(chunk_count=9)})
    queue = FakeQueue()

    _run(documents, artifacts, FakeAudit(), FakeEvents(), queue)

    assert artifacts.processed == {}
    assert _step_done(queue).reasonCode == CHUNKS_UNREADABLE_V1


def test_a_missing_document_is_permanent() -> None:
    worker = _worker(FakeDocuments(), FakeArtifacts(), FakeAudit(), FakeEvents(), FakeQueue())

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body())))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_an_archived_document_is_a_no_op() -> None:
    documents = FakeDocuments([make_document(archived=True)])
    artifacts = FakeArtifacts({SOURCE_KEY: chunks_payload()})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.gets == []
    assert artifacts.puts == []
    assert queue.messages == []
    assert audit.entries == []
    assert events.events == []


def test_a_quarantined_document_is_a_no_op() -> None:
    documents = FakeDocuments([make_document(status=DocumentStatus.QUARANTINED)])
    artifacts = FakeArtifacts({SOURCE_KEY: chunks_payload()})
    queue = FakeQueue()

    _run(documents, artifacts, FakeAudit(), FakeEvents(), queue)

    assert queue.messages == []


def test_a_tenant_mismatch_is_permanent() -> None:
    worker = _worker(
        FakeDocuments([make_document()]),
        FakeArtifacts({SOURCE_KEY: chunks_payload()}),
        FakeAudit(),
        FakeEvents(),
        FakeQueue(),
    )

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body(tenant="other"))))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


@pytest.mark.parametrize("overrides", [{"acl_groups": ()}, {"doc_class": ""}])
def test_missing_access_metadata_fails_closed(overrides: dict[str, object]) -> None:
    documents = FakeDocuments([make_document(**overrides)])
    artifacts = FakeArtifacts({SOURCE_KEY: chunks_payload()})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.gets == []
    assert artifacts.processed == {}
    assert audit.entries == []
    assert events.events == []
    assert _step_done(queue).reasonCode == DOCUMENT_METADATA_MISSING


def test_a_non_promotion_job_is_rejected() -> None:
    worker = _worker(FakeDocuments(), FakeArtifacts(), FakeAudit(), FakeEvents(), FakeQueue())

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body(step="REDACT"))))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_redelivery_does_not_duplicate_the_audit_or_event() -> None:
    data = chunks_payload()
    documents = FakeDocuments([make_document()])
    artifacts = FakeArtifacts({SOURCE_KEY: data})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()
    worker = _worker(documents, artifacts, audit, events, queue)

    asyncio.run(worker.handle_message(message(job_body())))
    asyncio.run(worker.handle_message(message(job_body())))

    assert len(audit.entries) == 1
    assert len(events.events) == 1
    assert documents.marked == [("doc-1", 1)]
    assert set(artifacts.puts) == {CHUNKS_KEY, MANIFEST_KEY}
    assert len(queue.messages) == 2
    assert queue.messages[1].dedup_id == "doc-1:v1:PROMOTE:attempt:1"


def test_step_done_dedup_id_changes_with_the_attempt() -> None:
    data = chunks_payload()
    documents = FakeDocuments([make_document()])
    audit = FakeAudit(existing=(("acme", "doc-1", 1),))
    queue = FakeQueue()
    worker = _worker(documents, FakeArtifacts({SOURCE_KEY: data}), audit, FakeEvents(), queue)

    asyncio.run(worker.handle_message(message(job_body(attempt=1))))
    asyncio.run(worker.handle_message(message(job_body(attempt=2))))

    assert [sent.dedup_id for sent in queue.messages] == [
        "doc-1:v1:PROMOTE:attempt:1",
        "doc-1:v1:PROMOTE:attempt:2",
    ]


def test_recovery_after_the_status_write_without_an_audit_still_publishes() -> None:
    data = chunks_payload()
    documents = FakeDocuments([make_document(status=DocumentStatus.PROCESSED)])
    documents.conditional_fails = True
    artifacts = FakeArtifacts({SOURCE_KEY: data})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert len(audit.entries) == 1
    assert len(events.events) == 1
    assert _step_done(queue).outcome == "succeeded"


def test_transient_source_failure_propagates() -> None:
    artifacts = FakeArtifacts(
        get_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"),
    )
    queue = FakeQueue()
    worker = _worker(FakeDocuments([make_document()]), artifacts, FakeAudit(), FakeEvents(), queue)

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert queue.messages == []


def test_a_permanent_source_failure_that_is_not_missing_propagates() -> None:
    artifacts = FakeArtifacts(get_error=PermanentError(ErrorCode.VALIDATION_FAILED, "unexpected"))
    queue = FakeQueue()
    worker = _worker(FakeDocuments([make_document()]), artifacts, FakeAudit(), FakeEvents(), queue)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body())))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_a_concurrent_archive_aborts_promotion_without_writing() -> None:
    documents = FakeDocuments([make_document()])
    documents.conditional_fails = True
    original_get = documents.get
    reads: list[tuple[str, int]] = []

    async def get_archived_on_second_read(doc_id: str, version: int):
        reads.append((doc_id, version))
        if len(reads) == 1:
            return await original_get(doc_id, version)
        return make_document(archived=True)

    documents.get = get_archived_on_second_read  # type: ignore[method-assign]
    artifacts = FakeArtifacts({SOURCE_KEY: chunks_payload()})
    audit = FakeAudit()
    events = FakeEvents()
    queue = FakeQueue()

    _run(documents, artifacts, audit, events, queue)

    assert artifacts.processed == {}
    assert audit.entries == []
    assert events.events == []
    assert queue.messages == []


def test_transient_processed_store_failure_propagates() -> None:
    artifacts = FakeArtifacts(
        {SOURCE_KEY: chunks_payload()},
        put_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"),
    )
    audit = FakeAudit()
    queue = FakeQueue()
    worker = _worker(FakeDocuments([make_document()]), artifacts, audit, FakeEvents(), queue)

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert audit.entries == []
    assert queue.messages == []


def test_transient_audit_failure_propagates_after_the_event_is_published() -> None:
    audit = FakeAudit()
    audit.write_error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3")
    events = FakeEvents()
    queue = FakeQueue()
    worker = _worker(
        FakeDocuments([make_document()]),
        FakeArtifacts({SOURCE_KEY: chunks_payload()}),
        audit,
        events,
        queue,
    )

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert queue.messages == []
    assert len(events.events) == 1


def test_transient_queue_failure_propagates_after_the_event_is_published() -> None:
    events = FakeEvents()
    queue = FakeQueue(send_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "sqs"))
    worker = _worker(
        FakeDocuments([make_document()]),
        FakeArtifacts({SOURCE_KEY: chunks_payload()}),
        FakeAudit(),
        events,
        queue,
    )

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert len(events.events) == 1


def test_transient_event_failure_propagates_before_the_audit_and_message() -> None:
    events = FakeEvents(publish_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "bus"))
    audit = FakeAudit()
    queue = FakeQueue()
    worker = _worker(
        FakeDocuments([make_document()]),
        FakeArtifacts({SOURCE_KEY: chunks_payload()}),
        audit,
        events,
        queue,
    )

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert audit.entries == []
    assert queue.messages == []


def test_redelivery_after_a_transient_event_failure_still_publishes() -> None:
    data = chunks_payload()
    documents = FakeDocuments([make_document()])
    events = FakeEvents(fail_times=1)
    audit = FakeAudit()
    queue = FakeQueue()
    worker = _worker(documents, FakeArtifacts({SOURCE_KEY: data}), audit, events, queue)

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert audit.entries == []
    assert queue.messages == []

    asyncio.run(worker.handle_message(message(job_body())))

    assert len(events.events) == 1
    assert len(audit.entries) == 1
    assert _step_done(queue).outcome == "succeeded"


def test_processed_keys_follow_the_documented_layout() -> None:
    assert processed_prefix("acme", "doc-1", 2) == "processed/acme/doc-1/v2"
    assert processed_chunks_key("acme", "doc-1", 2) == "processed/acme/doc-1/v2/chunks.json"
    assert processed_manifest_key("acme", "doc-1", 2) == "processed/acme/doc-1/v2/manifest.json"
