from __future__ import annotations

import asyncio
import logging

import pytest
from index_writer_fakes import (
    CHUNKS_KEY,
    DOC_ID,
    FIXED_NOW,
    MANIFEST_KEY,
    MODEL,
    PARENT_ID,
    TENANT,
    VECTOR,
    VERSION,
    FakeChunkStore,
    FakeDocuments,
    FakeEmbeddingCache,
    FakeManifestRepository,
    FakeOpenSearch,
    FakeProcessedChunksRepository,
    cache_with,
    child_id,
    job_body,
    make_chunk_document,
    make_manifest,
    make_service,
    message,
)

import rag.index_writer.business.writer as writer_module
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.index_writer.business.writer import IndexWriterService
from rag.index_writer.models import DocumentMetadata


def _service(  # noqa: PLR0913 - one fake per repository
    *,
    document=None,
    manifest=None,
    cache=None,
    chunk_store=None,
    opensearch=None,
    documents=None,
) -> IndexWriterService:
    source = document or make_chunk_document()
    contract = manifest or make_manifest(source)
    return make_service(
        FakeManifestRepository({MANIFEST_KEY: contract}),
        FakeProcessedChunksRepository({CHUNKS_KEY: source}),
        cache or cache_with(source, contract),
        chunk_store or FakeChunkStore(),
        opensearch or FakeOpenSearch(),
        documents or FakeDocuments(),
    )


def _run(service: IndexWriterService, body: str | None = None) -> None:
    asyncio.run(service.handle_message(message(body or job_body())))


def test_the_first_batch_writes_children_and_their_parent() -> None:
    store = FakeChunkStore()
    index = FakeOpenSearch()

    _run(
        _service(chunk_store=store, opensearch=index),
        job_body(chunk_ids=[child_id(1)], batch_index=1, batch_count=2),
    )

    items = {item.chunk_id: item for item in store.items}
    assert set(items) == {child_id(1), PARENT_ID}
    child = items[child_id(1)]
    assert child.content_hash is not None
    assert child.acl_groups == ("/acme/geneva", "/acme/risk")
    assert child.doc_class == "regulated"
    assert child.entity_ids == ("entity-1",)
    assert child.core is None
    parent = items[PARENT_ID]
    assert parent.is_parent is True
    assert parent.content_hash is None
    assert parent.text == "The parent section text."

    actions, wait_for_last = index.bulk_calls[0]
    assert wait_for_last is False
    assert [action.chunk_id for action in actions] == [child_id(1)]
    document = actions[0].document
    assert document["text"] == "First child text."
    assert document["embedding"] == list(VECTOR)
    assert document["title"] == "1.1 Scope"
    assert document["sectionPath"] == ["1 Introduction", "1.1 Scope"]
    assert document["entityIds"] == ["entity-1"]
    assert document["embeddingModel"] == MODEL
    assert document["aclGroups"] == ["/acme/geneva", "/acme/risk"]
    assert document["docClass"] == "regulated"
    assert document["parentId"] == PARENT_ID


def test_the_last_batch_refreshes_cleans_and_marks_indexed() -> None:
    store = FakeChunkStore()
    index = FakeOpenSearch()
    documents = FakeDocuments()

    _run(
        _service(chunk_store=store, opensearch=index, documents=documents),
        job_body(batch_index=1, batch_count=1),
    )

    assert index.bulk_calls[0][1] is True
    assert index.delete_calls == [(DOC_ID, VERSION)]
    assert store.cleanup_calls == [(DOC_ID, VERSION)]
    assert documents.calls == [(DOC_ID, VERSION, FIXED_NOW)]


def test_a_parent_shared_by_two_children_is_written_once() -> None:
    store = FakeChunkStore()

    _run(_service(chunk_store=store), job_body(batch_index=1, batch_count=2))

    parent_items = [item for item in store.items if item.chunk_id == PARENT_ID]
    assert len(parent_items) == 1


def test_the_cache_is_read_by_the_manifest_content_hash() -> None:
    document = make_chunk_document()
    manifest = make_manifest(document)
    cache = cache_with(document, manifest)

    _run(
        _service(document=document, manifest=manifest, cache=cache),
        job_body(chunk_ids=[child_id(1)], batch_index=1, batch_count=2),
    )

    assert cache.gets == [(MODEL, manifest.contentHashes[child_id(1)])]


def test_a_missing_cached_vector_is_transient_and_writes_nothing() -> None:
    store = FakeChunkStore()
    index = FakeOpenSearch()
    documents = FakeDocuments()

    with pytest.raises(TransientError):
        _run(
            _service(
                cache=FakeEmbeddingCache(),
                chunk_store=store,
                opensearch=index,
                documents=documents,
            )
        )

    assert store.items == []
    assert index.bulk_calls == []
    assert documents.calls == []


@pytest.mark.parametrize(
    "manifest",
    [
        make_manifest(doc_id="other"),
        make_manifest(version=2),
        make_manifest(tenant="other"),
    ],
)
def test_a_manifest_for_another_identity_is_permanent(manifest) -> None:
    document = make_chunk_document()
    store = FakeChunkStore()

    with pytest.raises(PermanentError) as caught:
        _run(
            _service(
                document=document,
                manifest=manifest,
                cache=cache_with(document, make_manifest(document)),
                chunk_store=store,
            )
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert store.items == []


@pytest.mark.parametrize(
    "doc_id,version,tenant",
    [("other", VERSION, "acme"), (DOC_ID, 2, "acme"), (DOC_ID, VERSION, "other")],
)
def test_a_chunk_document_for_another_identity_is_permanent(
    doc_id: str,
    version: int,
    tenant: str,
) -> None:
    document = make_chunk_document(doc_id=doc_id, version=version, tenant=tenant)
    store = FakeChunkStore()

    with pytest.raises(PermanentError) as caught:
        _run(
            _service(
                document=document,
                manifest=make_manifest(),
                cache=cache_with(make_chunk_document(), make_manifest()),
                chunk_store=store,
            )
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert store.items == []


@pytest.mark.parametrize(
    "chunk_ids",
    [
        [PARENT_ID],
        [child_id(9)],
        [child_id(1), child_id(1)],
    ],
)
def test_an_invalid_chunk_selection_is_permanent(chunk_ids: list[str]) -> None:
    store = FakeChunkStore()

    with pytest.raises(PermanentError) as caught:
        _run(
            _service(chunk_store=store),
            job_body(chunk_ids=chunk_ids, batch_index=1, batch_count=2),
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert store.items == []


def test_a_missing_content_hash_is_permanent() -> None:
    document = make_chunk_document()
    manifest = make_manifest(document).model_copy(update={"contentHashes": {}})

    with pytest.raises(PermanentError) as caught:
        _run(
            _service(
                document=document,
                manifest=manifest,
                cache=FakeEmbeddingCache(),
            )
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_missing_parent_chunk_is_permanent() -> None:
    document = make_chunk_document()
    orphan = document.chunks[1].model_copy(update={"parent_id": "fffffffffffffff0"})
    document = document.model_copy(update={"chunks": [document.chunks[0], orphan]})

    with pytest.raises(PermanentError) as caught:
        _run(
            _service(
                document=document,
                manifest=make_manifest(make_chunk_document()),
                cache=cache_with(make_chunk_document(), make_manifest()),
            )
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_batch_index_beyond_the_count_is_permanent() -> None:
    with pytest.raises(PermanentError) as caught:
        _run(_service(), job_body(batch_index=3, batch_count=2))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_manifest_key_that_does_not_share_the_chunk_prefix_is_permanent() -> None:
    with pytest.raises(PermanentError) as caught:
        _run(
            _service(),
            job_body(
                chunks_key=CHUNKS_KEY,
                manifest_key="processed/acme/doc-1/v2/manifest.json",
            ),
        )

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_bulk_item_error_prevents_indexed() -> None:
    documents = FakeDocuments()
    index = FakeOpenSearch(errors=1)

    with pytest.raises(TransientError):
        _run(_service(opensearch=index, documents=documents))

    assert index.delete_calls == []
    assert documents.calls == []


def test_unprocessed_chunk_items_prevent_indexed_and_the_bulk_write() -> None:
    store = FakeChunkStore(unprocessed=1)
    index = FakeOpenSearch()
    documents = FakeDocuments()

    with pytest.raises(TransientError):
        _run(_service(chunk_store=store, opensearch=index, documents=documents))

    assert index.bulk_calls == []
    assert documents.calls == []


def test_unprocessed_old_version_deletes_prevent_indexed() -> None:
    store = FakeChunkStore(delete_unprocessed=1)
    documents = FakeDocuments()

    with pytest.raises(TransientError):
        _run(_service(chunk_store=store, documents=documents))

    assert documents.calls == []


def test_a_losing_indexed_guard_is_not_a_failure() -> None:
    documents = FakeDocuments(result=False)

    _run(_service(documents=documents))

    assert documents.calls == [(DOC_ID, VERSION, FIXED_NOW)]


def test_a_transient_manifest_read_failure_propagates() -> None:
    document = make_chunk_document()
    service = make_service(
        FakeManifestRepository(
            error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"),
        ),
        FakeProcessedChunksRepository({CHUNKS_KEY: document}),
        FakeEmbeddingCache(),
        FakeChunkStore(),
        FakeOpenSearch(),
        FakeDocuments(),
    )

    with pytest.raises(TransientError):
        _run(service)


def test_the_current_document_acl_and_class_override_the_manifest() -> None:
    document = make_chunk_document()
    manifest = make_manifest(document)
    cache = cache_with(document, manifest)
    store = FakeChunkStore()
    index = FakeOpenSearch()
    metadata = DocumentMetadata(
        doc_id=DOC_ID,
        version=VERSION,
        tenant=TENANT,
        acl_groups=("/acme/zurich",),
        doc_class="client",
        archived=False,
    )

    _run(
        _service(
            document=document,
            manifest=manifest,
            cache=cache,
            chunk_store=store,
            opensearch=index,
            documents=FakeDocuments(metadata=metadata),
        ),
        job_body(chunk_ids=[child_id(1)], batch_index=1, batch_count=2),
    )

    child = next(item for item in store.items if item.chunk_id == child_id(1))
    assert child.acl_groups == ("/acme/zurich",)
    assert child.doc_class == "client"
    parent = next(item for item in store.items if item.chunk_id == PARENT_ID)
    assert parent.acl_groups == ("/acme/zurich",)
    assert parent.doc_class == "client"
    action = index.bulk_calls[0][0][0]
    assert action.document["aclGroups"] == ["/acme/zurich"]
    assert action.document["docClass"] == "client"
    assert action.document["contentHash"] == manifest.contentHashes[child_id(1)]


def test_a_transient_document_read_propagates() -> None:
    error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "ddb")
    documents = FakeDocuments(get_error=error)

    with pytest.raises(TransientError):
        _run(_service(documents=documents))

    assert documents.calls == []


def test_a_missing_document_record_is_permanent() -> None:
    documents = FakeDocuments(metadata=None)

    with pytest.raises(PermanentError) as caught:
        _run(_service(documents=documents))

    assert caught.value.code is ErrorCode.NOT_FOUND
    assert documents.calls == []


def test_an_archived_document_is_rejected_before_any_write() -> None:
    store = FakeChunkStore()
    index = FakeOpenSearch()
    documents = FakeDocuments(
        metadata=DocumentMetadata(
            doc_id=DOC_ID,
            version=VERSION,
            tenant=TENANT,
            acl_groups=("/acme/geneva",),
            doc_class="regulated",
            archived=True,
        )
    )

    with pytest.raises(PermanentError) as caught:
        _run(_service(chunk_store=store, opensearch=index, documents=documents))

    assert caught.value.code is ErrorCode.CONFLICT
    assert store.items == []
    assert index.bulk_calls == []
    assert documents.calls == []


def test_a_transient_failure_does_not_count_a_failed_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed: list[int] = []
    monkeypatch.setattr(writer_module, "record_document_failed", lambda: failed.append(1))

    with pytest.raises(TransientError):
        _run(_service(cache=FakeEmbeddingCache()))

    assert failed == []


def test_a_permanent_failure_counts_a_failed_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed: list[int] = []
    monkeypatch.setattr(writer_module, "record_document_failed", lambda: failed.append(1))

    with pytest.raises(PermanentError):
        _run(_service(manifest=make_manifest(doc_id="other")))

    assert failed == [1]


def test_cache_reads_are_bounded() -> None:
    texts = tuple(f"Child text {index}" for index in range(20))
    document = make_chunk_document(texts=texts)
    manifest = make_manifest(document)
    cache = cache_with(document, manifest)

    _run(
        _service(document=document, manifest=manifest, cache=cache),
        job_body(
            chunk_ids=[child_id(index) for index in range(1, 21)],
            batch_index=1,
            batch_count=1,
        ),
    )

    assert 1 < cache.max_active <= 8


def test_chunk_text_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    sentinel = "PII-SENTINEL-DO-NOT-LOG"
    document = make_chunk_document(texts=(sentinel,))
    manifest = make_manifest(document)

    with caplog.at_level(logging.INFO):
        _run(
            _service(
                document=document,
                manifest=manifest,
                cache=cache_with(document, manifest),
            ),
            job_body(chunk_ids=[child_id(1)]),
        )

    assert sentinel not in caplog.text
    assert "children=1" in caplog.text
