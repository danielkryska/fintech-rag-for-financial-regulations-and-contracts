from __future__ import annotations

import asyncio

import pytest
from indexing_fakes import (
    CHUNKS_KEY,
    DOC_ID,
    EMBEDDING_MODEL,
    MANIFEST_KEY,
    VERSION,
    FakeDocuments,
    FakeProcessedStore,
    FakeQueue,
    chunk_ids,
    event_body,
    job,
    make_document,
    make_event,
    make_manifest,
    make_service,
    message,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import DocumentStatus, EmbedJob
from rag.indexing_coordinator.business.coordinator import (
    BATCH_SIZE,
    IndexingCoordinatorService,
    chunks_key_for,
    plan_batches,
)
from rag.indexing_coordinator.repositories.embedding_queue import EMBEDDING_QUEUE


def _run(
    service: IndexingCoordinatorService,
    *,
    body: str | None = None,
    receive_count: int = 1,
    message_id: str = "msg-1",
) -> None:
    asyncio.run(
        service.handle_message(
            message(
                body or event_body(make_event()),
                receive_count=receive_count,
                message_id=message_id,
            )
        )
    )


def _stack(
    *,
    manifest_chunk_count: int = 2,
    document: object | None = None,
    documents: FakeDocuments | None = None,
    processed: FakeProcessedStore | None = None,
    queue: FakeQueue | None = None,
) -> tuple[FakeProcessedStore, FakeDocuments, FakeQueue]:
    manifest = make_manifest(chunk_count=manifest_chunk_count)
    store = processed or FakeProcessedStore({MANIFEST_KEY: manifest})
    docs = documents or FakeDocuments([document or make_document()])
    embeds = queue or FakeQueue()
    return store, docs, embeds


def test_batches_are_at_most_64_with_one_based_indices() -> None:
    store, documents, queue = _stack(manifest_chunk_count=130)
    service = make_service(store, documents, queue)

    _run(service, body=event_body(make_event(chunk_count=130)))

    assert len(queue.messages) == 3
    bodies = [job(sent) for sent in queue.messages]
    assert [len(body.chunkIds) for body in bodies] == [64, 64, 2]
    assert [body.batchIndex for body in bodies] == [1, 2, 3]
    assert [body.batchCount for body in bodies] == [3, 3, 3]
    assert bodies[0].chunkIds == chunk_ids(130)[:BATCH_SIZE]
    assert bodies[-1].chunkIds == chunk_ids(130)[128:]
    assert all(body.docId == DOC_ID for body in bodies)
    assert all(body.version == VERSION for body in bodies)
    assert all(body.chunksKey == CHUNKS_KEY for body in bodies)
    assert all(body.embeddingModel == EMBEDDING_MODEL for body in bodies)


def test_jobs_carry_ids_only_and_use_the_configured_model() -> None:
    store, documents, queue = _stack()
    service = make_service(store, documents, queue, embedding_model="bge-m3")

    _run(service)

    assert len(queue.messages) == 1
    body = job(queue.messages[0])
    assert isinstance(body, EmbedJob)
    assert body.model_dump().keys() == {
        "docId",
        "version",
        "tenant",
        "embeddingModel",
        "chunksKey",
        "chunkIds",
        "batchIndex",
        "batchCount",
    }
    assert body.embeddingModel == "bge-m3"
    assert body.chunkIds == chunk_ids(2)


def test_messages_are_fifo_with_the_document_group_and_per_attempt_dedup() -> None:
    store, documents, queue = _stack(manifest_chunk_count=130)
    service = make_service(store, documents, queue)

    _run(service, body=event_body(make_event(chunk_count=130)), receive_count=3)

    assert [sent.queue for sent in queue.messages] == [EMBEDDING_QUEUE] * 3
    assert [sent.group_id for sent in queue.messages] == [DOC_ID] * 3
    assert [sent.dedup_id for sent in queue.messages] == [
        "doc-1:v1:batch1:m3a0de37932e8:a3",
        "doc-1:v1:batch2:m3a0de37932e8:a3",
        "doc-1:v1:batch3:m3a0de37932e8:a3",
    ]
    assert all(isinstance(sent.body, EmbedJob) for sent in queue.messages)


def test_processed_is_moved_to_indexing_before_the_batches_are_sent() -> None:
    order: list[str] = []
    store, documents, queue = _stack()
    documents.trace = order
    queue.trace = order
    service = make_service(store, documents, queue)

    _run(service)

    assert order == ["mark_indexing", "send"]
    assert documents.records[(DOC_ID, VERSION)].status is DocumentStatus.INDEXING
    assert len(queue.messages) == 1


def test_zero_children_marks_indexed_without_any_embed_job() -> None:
    store = FakeProcessedStore({MANIFEST_KEY: make_manifest(chunk_count=0)})
    documents = FakeDocuments([make_document()])
    queue = FakeQueue()
    service = make_service(store, documents, queue)

    _run(service, body=event_body(make_event(chunk_count=0)))

    assert queue.messages == []
    assert documents.indexed_calls == [(DOC_ID, VERSION)]
    assert documents.indexing_calls == []
    assert documents.records[(DOC_ID, VERSION)].status is DocumentStatus.INDEXED


def test_a_lost_status_guard_sends_no_batches() -> None:
    store, documents, queue = _stack()
    documents.conditional_fails = True
    service = make_service(store, documents, queue)

    _run(service)

    assert queue.messages == []
    assert documents.records[(DOC_ID, VERSION)].status is DocumentStatus.PROCESSED


def test_an_already_indexed_document_is_skipped() -> None:
    store, documents, queue = _stack(document=make_document(status=DocumentStatus.INDEXED))
    service = make_service(store, documents, queue)

    _run(service)

    assert queue.messages == []
    assert documents.indexing_calls == []
    assert documents.indexed_calls == []


@pytest.mark.parametrize(
    "document",
    [
        make_document(archived=True),
        make_document(status=DocumentStatus.QUARANTINED),
        make_document(tenant="other"),
    ],
)
def test_archived_quarantined_or_foreign_documents_stop_without_work(document: object) -> None:
    store, documents, queue = _stack(document=document)
    service = make_service(store, documents, queue)

    _run(service)

    assert queue.messages == []
    assert documents.indexing_calls == []
    assert documents.indexed_calls == []


@pytest.mark.parametrize("overrides", [{"doc_id": "other"}, {"version": 2}, {"tenant": "other"}])
def test_a_manifest_for_another_identity_is_permanent(overrides: dict[str, object]) -> None:
    manifest = make_manifest(**overrides)
    store = FakeProcessedStore({MANIFEST_KEY: manifest})
    documents = FakeDocuments([make_document()])
    queue = FakeQueue()
    service = make_service(store, documents, queue)

    with pytest.raises(PermanentError) as caught:
        _run(service)

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_an_event_chunk_count_that_disagrees_with_the_manifest_is_permanent() -> None:
    store, documents, queue = _stack()
    service = make_service(store, documents, queue)

    with pytest.raises(PermanentError) as caught:
        _run(service, body=event_body(make_event(chunk_count=99)))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_a_manifest_chunk_count_that_disagrees_with_its_hashes_is_permanent() -> None:
    manifest = make_manifest(chunk_count=3, ids=chunk_ids(2))
    store = FakeProcessedStore({MANIFEST_KEY: manifest})
    documents = FakeDocuments([make_document()])
    queue = FakeQueue()
    service = make_service(store, documents, queue)

    with pytest.raises(PermanentError) as caught:
        _run(service, body=event_body(make_event(chunk_count=3)))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_a_missing_manifest_is_permanent() -> None:
    store = FakeProcessedStore()
    documents = FakeDocuments([make_document()])
    queue = FakeQueue()
    service = make_service(store, documents, queue)

    with pytest.raises(PermanentError) as caught:
        _run(service)

    assert caught.value.code is ErrorCode.NOT_FOUND
    assert queue.messages == []


def test_a_transient_manifest_failure_propagates() -> None:
    error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3")
    store = FakeProcessedStore(error=error)
    documents = FakeDocuments([make_document()])
    queue = FakeQueue()
    service = make_service(store, documents, queue)

    with pytest.raises(TransientError):
        _run(service)

    assert queue.messages == []


def test_an_indexing_redelivery_replans_without_a_second_status_write() -> None:
    store, documents, queue = _stack(document=make_document(status=DocumentStatus.INDEXING))
    service = make_service(store, documents, queue)

    _run(service, receive_count=2)

    assert documents.indexing_calls == []
    assert documents.indexed_calls == []
    assert len(queue.messages) == 1
    assert queue.messages[0].dedup_id == "doc-1:v1:batch1:m3a0de37932e8:a2"


def test_a_reindex_event_is_not_deduplicated_against_the_first_ingestion() -> None:
    store, documents, queue = _stack(document=make_document(status=DocumentStatus.INDEXING))
    service = make_service(store, documents, queue)

    _run(service, message_id="msg-1", receive_count=1)
    _run(service, message_id="msg-2", receive_count=1)

    assert len(queue.messages) == 2
    assert queue.messages[0].dedup_id != queue.messages[1].dedup_id
    assert queue.messages[1].dedup_id == "doc-1:v1:batch1:m95a0deee3cd5:a1"


def test_a_send_failure_leaves_indexing_and_a_redelivery_replans() -> None:
    store, documents, queue = _stack()
    queue.send_error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "sqs")
    service = make_service(store, documents, queue)

    with pytest.raises(TransientError):
        _run(service)

    assert queue.messages == []
    assert documents.records[(DOC_ID, VERSION)].status is DocumentStatus.INDEXING

    queue.send_error = None
    retry = make_service(store, documents, queue)
    _run(retry, receive_count=2)

    assert documents.indexing_calls == [(DOC_ID, VERSION)]
    assert len(queue.messages) == 1
    assert queue.messages[0].dedup_id == "doc-1:v1:batch1:m3a0de37932e8:a2"


def test_an_unexpected_status_fails_closed() -> None:
    store, documents, queue = _stack(document=make_document(status=DocumentStatus.REDACTING))
    service = make_service(store, documents, queue)

    with pytest.raises(PermanentError) as caught:
        _run(service)

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_plan_batches_is_deterministic_and_sorted() -> None:
    ids = ["b", "a", "c"]

    assert plan_batches(ids) == [["a", "b", "c"]]
    assert plan_batches(ids) == plan_batches(ids)
    assert plan_batches([]) == []


def test_chunks_key_is_derived_from_the_manifest_prefix() -> None:
    assert chunks_key_for(MANIFEST_KEY) == CHUNKS_KEY


def test_a_non_manifest_key_is_rejected() -> None:
    with pytest.raises(PermanentError) as caught:
        chunks_key_for("processed/acme/doc-1/v1/chunks.json")

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
