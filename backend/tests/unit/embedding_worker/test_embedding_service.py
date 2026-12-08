from __future__ import annotations

import asyncio
import logging

import pytest
from embedding_fakes import (
    CHUNKS_KEY,
    DOC_ID,
    MANIFEST_KEY,
    MODEL,
    VERSION,
    FakeCache,
    FakeModelAdapter,
    FakeProcessedStore,
    FakeQueue,
    child_id,
    expected_hash,
    job_body,
    make_chunk_document,
    make_service,
    message,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import DocumentStatus, IndexWriteJob
from rag.embedding_worker.business.embedder import EmbeddingService, manifest_key_for
from rag.embedding_worker.repositories.index_writer_queue import INDEX_WRITER_QUEUE
from rag.temp_reg_worker.business.manifest import build_manifest
from rag.temp_reg_worker.models import ChunkDocument as TempChunkDocument
from rag.temp_reg_worker.models import DocumentInfo


def _run(
    service: EmbeddingService,
    *,
    body: str | None = None,
    receive_count: int = 1,
) -> None:
    asyncio.run(service.handle_message(message(body or job_body(), receive_count=receive_count)))


def _stack(  # noqa: PLR0913 - one keyword per fake
    *,
    texts: tuple[str, ...] = ("First child text.", "Second child text."),
    cores: tuple[tuple[int, int] | None, ...] | None = None,
    cache: FakeCache | None = None,
    adapter: FakeModelAdapter | None = None,
    queue: FakeQueue | None = None,
    processed: FakeProcessedStore | None = None,
) -> tuple[FakeProcessedStore, FakeCache, FakeModelAdapter, FakeQueue]:
    document = make_chunk_document(texts=texts, cores=cores)
    store = processed or FakeProcessedStore({CHUNKS_KEY: document})
    embedding_cache = cache or FakeCache()
    model = adapter or FakeModelAdapter()
    writer = queue or FakeQueue()
    return store, embedding_cache, model, writer


def _writer_job(queue: FakeQueue) -> IndexWriteJob:
    assert len(queue.messages) == 1
    body = queue.messages[0].body
    assert isinstance(body, IndexWriteJob)
    return body


def test_a_cache_hit_makes_no_model_call() -> None:
    texts = ("First child text.", "Second child text.")
    cache = FakeCache(
        {
            f"EMB#{MODEL}#{expected_hash(texts[0])}": (0.5,) * 1024,
            f"EMB#{MODEL}#{expected_hash(texts[1])}": (0.5,) * 1024,
        }
    )
    store, cache, adapter, queue = _stack(texts=texts, cache=cache)

    _run(make_service(store, cache, adapter, queue))

    assert adapter.calls == []
    assert cache.puts == []
    assert len(queue.messages) == 1


def test_cache_misses_are_embedded_sixteen_per_call() -> None:
    texts = tuple(f"Child text {index}" for index in range(20))
    store, cache, adapter, queue = _stack(texts=texts)

    _run(
        make_service(store, cache, adapter, queue),
        body=job_body(chunk_ids=[child_id(index) for index in range(1, 21)]),
    )

    assert [len(call) for call in adapter.calls] == [16, 4]
    assert len(cache.puts) == 20


def test_new_cache_items_are_written_before_the_index_job() -> None:
    order: list[str] = []
    store, cache, adapter, queue = _stack()
    cache.trace = order
    queue.trace = order

    _run(make_service(store, cache, adapter, queue))

    assert order == ["put", "put", "send"]


def test_cache_items_use_the_shared_embedding_hash() -> None:
    texts = ("First child text.", "Second child text.")
    store, cache, adapter, queue = _stack(texts=texts)

    _run(make_service(store, cache, adapter, queue))

    stored = {(entry.embedding_model, entry.content_hash) for entry in cache.puts}
    assert stored == {
        (MODEL, expected_hash(texts[0])),
        (MODEL, expected_hash(texts[1])),
    }


def test_core_offsets_trim_the_embedding_text() -> None:
    text = "overlap-head core text overlap-tail"
    start = text.index("core")
    end = start + len("core text")
    store, cache, adapter, queue = _stack(texts=(text,), cores=((start, end),))

    _run(
        make_service(store, cache, adapter, queue),
        body=job_body(chunk_ids=[child_id(1)]),
    )

    assert adapter.calls == [("1 Introduction\n\ncore text",)]


def test_the_index_write_job_carries_ids_only_with_the_derived_manifest_key() -> None:
    store, cache, adapter, queue = _stack()

    _run(make_service(store, cache, adapter, queue), receive_count=2)

    body = _writer_job(queue)
    assert body.model_dump().keys() == {
        "docId",
        "version",
        "tenant",
        "embeddingModel",
        "chunksKey",
        "manifestKey",
        "chunkIds",
        "batchIndex",
        "batchCount",
    }
    assert body.manifestKey == MANIFEST_KEY
    assert body.chunkIds == [child_id(1), child_id(2)]
    assert body.embeddingModel == MODEL
    sent = queue.messages[0]
    assert sent.queue == INDEX_WRITER_QUEUE
    assert sent.group_id == DOC_ID
    assert sent.dedup_id == f"{DOC_ID}:v{VERSION}:batch1:m3a0de37932e8:a2"
    assert sent.attributes["Authorization"] == "Bearer ingest-token"


def test_a_reindex_delivery_gets_a_distinct_index_write_job() -> None:
    store, cache, adapter, queue = _stack()
    service = make_service(store, cache, adapter, queue)

    asyncio.run(service.handle_message(message(job_body(), message_id="msg-1")))
    asyncio.run(service.handle_message(message(job_body(), message_id="msg-2")))

    assert len(queue.messages) == 2
    assert queue.messages[0].dedup_id != queue.messages[1].dedup_id


def test_duplicate_content_is_embedded_once() -> None:
    texts = ("Same child text.", "Same child text.")
    store, cache, adapter, queue = _stack(texts=texts)

    _run(make_service(store, cache, adapter, queue))

    assert [len(call) for call in adapter.calls] == [1]
    assert len(cache.puts) == 1


def test_a_redelivery_after_a_queue_failure_is_a_cache_hit() -> None:
    store, cache, adapter, queue = _stack()
    queue.send_error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "sqs")
    service = make_service(store, cache, adapter, queue)

    with pytest.raises(TransientError):
        _run(service)

    assert len(cache.puts) == 2
    assert adapter.calls == [
        ("1 Introduction\n\nFirst child text.", "1 Introduction\n\nSecond child text.")
    ]

    queue.send_error = None
    retry = make_service(store, cache, adapter, queue)
    _run(retry, receive_count=2)

    assert len(adapter.calls) == 1
    assert len(queue.messages) == 1


@pytest.mark.parametrize(
    "overrides",
    [{"doc_id": "other"}, {"version": 2}, {"tenant": "other"}],
)
def test_a_chunk_document_for_another_identity_is_permanent(
    overrides: dict[str, object],
) -> None:
    document = make_chunk_document(**overrides)
    store = FakeProcessedStore({CHUNKS_KEY: document})
    cache, adapter, queue = FakeCache(), FakeModelAdapter(), FakeQueue()

    with pytest.raises(PermanentError) as caught:
        _run(make_service(store, cache, adapter, queue))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert adapter.calls == []
    assert queue.messages == []


def test_a_missing_chunk_document_is_permanent() -> None:
    store = FakeProcessedStore()
    cache, adapter, queue = FakeCache(), FakeModelAdapter(), FakeQueue()

    with pytest.raises(PermanentError) as caught:
        _run(make_service(store, cache, adapter, queue))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_a_transient_store_failure_propagates() -> None:
    store = FakeProcessedStore(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"))
    cache, adapter, queue = FakeCache(), FakeModelAdapter(), FakeQueue()

    with pytest.raises(TransientError):
        _run(make_service(store, cache, adapter, queue))

    assert adapter.calls == []
    assert queue.messages == []


@pytest.mark.parametrize(
    "chunk_ids",
    [
        [child_id(0)],
        [child_id(9)],
        [child_id(1), child_id(1)],
    ],
)
def test_an_invalid_chunk_selection_is_permanent(chunk_ids: list[str]) -> None:
    store, cache, adapter, queue = _stack()

    with pytest.raises(PermanentError) as caught:
        _run(make_service(store, cache, adapter, queue), body=job_body(chunk_ids=chunk_ids))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert adapter.calls == []


def test_a_model_mismatch_is_permanent() -> None:
    store, cache, _, queue = _stack()
    adapter = FakeModelAdapter(model_id="amazon.titan-embed-text-v2:0")

    with pytest.raises(PermanentError) as caught:
        _run(make_service(store, cache, adapter, queue))

    assert caught.value.code is ErrorCode.CONFIGURATION


def test_a_batch_index_beyond_the_count_is_permanent() -> None:
    store, cache, adapter, queue = _stack()

    with pytest.raises(PermanentError) as caught:
        _run(
            make_service(store, cache, adapter, queue),
            body=job_body(batch_index=3, batch_count=2),
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_chunks_key_that_is_not_a_chunks_path_is_permanent() -> None:
    with pytest.raises(PermanentError) as caught:
        manifest_key_for("processed/acme/doc-1/v1/chunks.json.bak")

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_transient_cache_read_failure_propagates() -> None:
    store, cache, adapter, queue = _stack(
        cache=FakeCache(get_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "ddb"))
    )

    with pytest.raises(TransientError):
        _run(make_service(store, cache, adapter, queue))

    assert adapter.calls == []
    assert queue.messages == []


def test_a_transient_model_failure_writes_and_sends_nothing() -> None:
    store, cache, adapter, queue = _stack(
        adapter=FakeModelAdapter(error=TransientError(ErrorCode.THROTTLED, "model"))
    )

    with pytest.raises(TransientError):
        _run(make_service(store, cache, adapter, queue))

    assert cache.puts == []
    assert queue.messages == []


def test_a_transient_cache_write_failure_sends_nothing() -> None:
    store, cache, adapter, queue = _stack(
        cache=FakeCache(put_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "ddb"))
    )

    with pytest.raises(TransientError):
        _run(make_service(store, cache, adapter, queue))

    assert queue.messages == []


def test_the_index_job_matches_the_manifest_key_derivation() -> None:
    assert manifest_key_for(CHUNKS_KEY) == MANIFEST_KEY


def test_cache_reads_are_bounded() -> None:
    texts = tuple(f"Child text {index}" for index in range(20))
    entries = {f"EMB#{MODEL}#{expected_hash(text)}": (0.5,) * 1024 for text in texts}
    cache = FakeCache(entries)
    store, cache, adapter, queue = _stack(texts=texts, cache=cache)

    _run(
        make_service(store, cache, adapter, queue),
        body=job_body(chunk_ids=[child_id(index) for index in range(1, 21)]),
    )

    assert 1 < cache.max_active <= 8


def test_chunk_text_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    sentinel = "PII-SENTINEL-DO-NOT-LOG"
    store, cache, adapter, queue = _stack(texts=(sentinel,))

    with caplog.at_level(logging.INFO):
        _run(
            make_service(store, cache, adapter, queue),
            body=job_body(chunk_ids=[child_id(1)]),
        )

    assert sentinel not in caplog.text
    assert "cache_misses=1" in caplog.text


def test_manifest_hashes_and_worker_hashes_agree() -> None:
    store, cache, adapter, queue = _stack()
    document = TempChunkDocument.model_validate(
        store.documents[CHUNKS_KEY].model_dump(by_alias=True)
    )
    manifest = build_manifest(
        DocumentInfo(
            doc_id=DOC_ID,
            version=VERSION,
            tenant="acme",
            acl_groups=("/acme/geneva",),
            doc_class="regulated",
            status=DocumentStatus.PROCESSED,
            archived=False,
        ),
        document,
    )

    _run(make_service(store, cache, adapter, queue))

    assert {entry.content_hash for entry in cache.puts} == set(manifest["contentHashes"].values())
