from __future__ import annotations

import asyncio
import json
import struct
from datetime import UTC, datetime
from typing import Any

import pytest
from botocore.exceptions import ClientError
from index_writer_fakes import (
    CHUNKS_KEY,
    DOC_ID,
    MANIFEST_KEY,
    MODEL,
    VERSION,
    child_id,
    make_chunk_document,
    make_manifest,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.index_writer.models import ChunkStoreItem
from rag.index_writer.repositories.chunk_store import (
    ChunkStoreRepository,
    serialize_item,
    version_pk,
)
from rag.index_writer.repositories.chunks import ProcessedChunksRepository
from rag.index_writer.repositories.documents import IndexingDocumentsRepository
from rag.index_writer.repositories.embedding_cache import (
    EmbeddingVectorCacheRepository,
    cache_key,
)
from rag.index_writer.repositories.manifest import ManifestRepository


class FakeBody:
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.closed = False

    async def read(self) -> bytes:
        return self._content

    def close(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(  # noqa: PLR0913 - one optional fake per call shape
        self,
        *,
        get_body: bytes | None = None,
        get_error: Exception | None = None,
        get_item: dict[str, Any] | None = None,
        item_error: Exception | None = None,
        query_pages: list[dict[str, Any]] | None = None,
        query_error: Exception | None = None,
        batch_responses: list[dict[str, Any]] | None = None,
        batch_error: Exception | None = None,
        scan_pages: list[dict[str, Any]] | None = None,
        scan_error: Exception | None = None,
        update_error: Exception | None = None,
    ) -> None:
        self.get_body = get_body
        self.get_error = get_error
        self.get_item_response = get_item or {}
        self.item_error = item_error
        self.query_pages = list(query_pages or [])
        self.query_error = query_error
        self.batch_responses = list(batch_responses or [])
        self.batch_error = batch_error
        self.scan_pages = list(scan_pages or [])
        self.scan_error = scan_error
        self.update_error = update_error
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.body = FakeBody(get_body or b"")

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_object", kwargs))
        if self.get_error is not None:
            raise self.get_error
        return {"Body": self.body}

    async def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_item", kwargs))
        if self.item_error is not None:
            raise self.item_error
        return self.get_item_response

    async def query(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("query", kwargs))
        if self.query_error is not None:
            raise self.query_error
        return self.query_pages.pop(0) if self.query_pages else {}

    async def batch_write_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("batch_write_item", kwargs))
        if self.batch_error is not None:
            raise self.batch_error
        return self.batch_responses.pop(0) if self.batch_responses else {}

    async def scan(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("scan", kwargs))
        if self.scan_error is not None:
            raise self.scan_error
        return self.scan_pages.pop(0) if self.scan_pages else {}

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("update_item", kwargs))
        if self.update_error is not None:
            raise self.update_error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


def _now() -> datetime:
    return datetime(2026, 12, 7, tzinfo=UTC)


def _manifest(client: FakeClient) -> ManifestRepository:
    return ManifestRepository(FakeSession(client), "rag-processed")  # type: ignore[arg-type]


def _chunks(client: FakeClient) -> ProcessedChunksRepository:
    return ProcessedChunksRepository(FakeSession(client), "rag-processed")  # type: ignore[arg-type]


def _cache(client: FakeClient) -> EmbeddingVectorCacheRepository:
    return EmbeddingVectorCacheRepository(FakeSession(client), "rag-chunks")  # type: ignore[arg-type]


def _store(client: FakeClient) -> ChunkStoreRepository:
    return ChunkStoreRepository(FakeSession(client), "rag-chunks")  # type: ignore[arg-type]


def _documents(client: FakeClient) -> IndexingDocumentsRepository:
    return IndexingDocumentsRepository(FakeSession(client), "rag-documents")  # type: ignore[arg-type]


def test_get_manifest_parses_and_closes_the_body() -> None:
    manifest = make_manifest()
    body = manifest.model_dump_json(by_alias=True).encode("utf-8")
    client = FakeClient(get_body=body)

    found = asyncio.run(_manifest(client).get(MANIFEST_KEY))

    assert found == manifest
    assert client.calls[0][1] == {"Bucket": "rag-processed", "Key": MANIFEST_KEY}
    assert client.body.closed is True


def test_a_missing_manifest_is_permanent() -> None:
    client = FakeClient(get_error=client_error("NoSuchKey", 404))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_manifest(client).get(MANIFEST_KEY))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_an_unreadable_manifest_is_permanent() -> None:
    client = FakeClient(get_body=b"not-json")

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_manifest(client).get(MANIFEST_KEY))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_manifest_store_error_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalError"))

    with pytest.raises(TransientError):
        asyncio.run(_manifest(client).get(MANIFEST_KEY))


def test_get_chunks_parses_the_document() -> None:
    document = make_chunk_document()
    body = document.model_dump_json(by_alias=True).encode("utf-8")
    client = FakeClient(get_body=body)

    found = asyncio.run(_chunks(client).get_chunks(CHUNKS_KEY))

    assert found == document
    assert client.body.closed is True


def test_a_missing_chunk_document_is_permanent() -> None:
    client = FakeClient(get_error=client_error("NoSuchKey", 404))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_chunks(client).get_chunks(CHUNKS_KEY))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_an_unreadable_chunk_document_is_permanent() -> None:
    client = FakeClient(get_body=b"not-json")

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_chunks(client).get_chunks(CHUNKS_KEY))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_chunk_document_without_entity_ids_is_unreadable() -> None:
    document = make_chunk_document().model_dump(by_alias=True)
    for chunk in document["chunks"]:
        chunk.pop("entityIds")
    client = FakeClient(get_body=json.dumps(document).encode("utf-8"))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_chunks(client).get_chunks(CHUNKS_KEY))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_cache_hit_unpacks_little_endian_float32() -> None:
    vector = (0.25, -0.5, 1.5)
    client = FakeClient(
        get_item={"Item": {"PK": {"S": "x"}, "vector": {"B": struct.pack("<3f", *vector)}}}
    )

    found = asyncio.run(_cache(client).get(MODEL, "a" * 64))

    assert found == pytest.approx(vector)
    _, kwargs = client.calls[0]
    assert kwargs["Key"] == {"PK": {"S": cache_key(MODEL, "a" * 64)}}
    assert kwargs["ConsistentRead"] is True


def test_a_cache_miss_returns_none() -> None:
    assert asyncio.run(_cache(FakeClient(get_item={})).get(MODEL, "a" * 64)) is None


def test_a_truncated_cached_vector_is_transient() -> None:
    client = FakeClient(get_item={"Item": {"PK": {"S": "x"}, "vector": {"B": b"\x00\x00\x00"}}})

    with pytest.raises(TransientError):
        asyncio.run(_cache(client).get(MODEL, "a" * 64))


def test_serialize_item_keeps_the_identity_and_section_data() -> None:
    item = ChunkStoreItem(
        chunk_id=child_id(1),
        doc_id=DOC_ID,
        version=VERSION,
        tenant="acme",
        is_parent=False,
        text="chunk text",
        section_path=("1 Introduction",),
        parent_id="parent",
        prev_id=None,
        next_id=None,
        page_start=1,
        page_end=2,
        core=(1, 5),
        part=1,
        part_count=2,
        entity_ids=("entity-1",),
        content_hash="a" * 64,
        acl_groups=("/acme/geneva",),
        doc_class="regulated",
    )

    row = serialize_item(item)

    assert row["PK"] == {"S": f"C#{child_id(1)}"}
    assert row["GSI1PK"] == {"S": version_pk(DOC_ID, VERSION)}
    assert row["GSI1SK"] == {"S": "000001"}
    assert row["contentHash"] == {"S": "a" * 64}
    assert row["coreStart"] == {"N": "1"}
    assert row["coreEnd"] == {"N": "5"}
    assert row["aclGroups"] == {"L": [{"S": "/acme/geneva"}]}


def test_put_items_batches_by_twenty_five_and_reports_unprocessed() -> None:
    items = [
        ChunkStoreItem(
            chunk_id=f"{index:016x}",
            doc_id=DOC_ID,
            version=VERSION,
            tenant="acme",
            is_parent=False,
            text="text",
            section_path=(),
            parent_id=None,
            prev_id=None,
            next_id=None,
            page_start=1,
            page_end=1,
            core=None,
            part=index,
            part_count=30,
            entity_ids=(),
            content_hash="a" * 64,
            acl_groups=("/acme/geneva",),
            doc_class="regulated",
        )
        for index in range(30)
    ]
    client = FakeClient(batch_responses=[{"UnprocessedItems": {"rag-chunks": [{}]}}, {}])

    unprocessed = asyncio.run(_store(client).put_items(items))

    assert unprocessed == 1
    batch_calls = [kwargs for name, kwargs in client.calls if name == "batch_write_item"]
    assert [len(call["RequestItems"]["rag-chunks"]) for call in batch_calls] == [25, 5]


def test_query_version_keys_paginates_the_gsi1() -> None:
    client = FakeClient(
        query_pages=[
            {"Items": [{"PK": {"S": "C#a"}}], "LastEvaluatedKey": {"PK": {"S": "C#a"}}},
            {"Items": [{"PK": {"S": "C#b"}}]},
        ]
    )

    keys = asyncio.run(_store(client).query_version_keys(DOC_ID, 2))

    assert keys == ["C#a", "C#b"]
    first, second = [kwargs for name, kwargs in client.calls if name == "query"]
    assert first["KeyConditionExpression"] == "#gsi1pk = :pk"
    assert first["ExpressionAttributeValues"][":pk"] == {"S": version_pk(DOC_ID, 2)}
    assert first["ProjectionExpression"] == "#pk"
    assert second["ExclusiveStartKey"] == {"PK": {"S": "C#a"}}


def test_delete_old_versions_queries_each_older_version_and_deletes() -> None:
    client = FakeClient(
        query_pages=[
            {"Items": [{"PK": {"S": "C#old1"}}]},
            {"Items": [{"PK": {"S": "C#old2"}}]},
        ],
        batch_responses=[{}, {}],
    )

    unprocessed = asyncio.run(_store(client).delete_old_versions(DOC_ID, 3))

    assert unprocessed == 0
    query_calls = [kwargs for name, kwargs in client.calls if name == "query"]
    assert [call["ExpressionAttributeValues"][":pk"]["S"] for call in query_calls] == [
        version_pk(DOC_ID, 1),
        version_pk(DOC_ID, 2),
    ]
    delete_calls = [kwargs for name, kwargs in client.calls if name == "batch_write_item"]
    assert [call["RequestItems"]["rag-chunks"] for call in delete_calls] == [
        [{"DeleteRequest": {"Key": {"PK": {"S": "C#old1"}}}}],
        [{"DeleteRequest": {"Key": {"PK": {"S": "C#old2"}}}}],
    ]


def test_iter_children_scans_with_the_parent_filter_and_paginates() -> None:
    client = FakeClient(
        scan_pages=[
            {
                "Items": [{"chunkId": {"S": "child-1"}, "isParent": {"BOOL": False}}],
                "LastEvaluatedKey": {"PK": {"S": "C#child-1"}},
            },
            {"Items": [{"chunkId": {"S": "child-2"}, "isParent": {"BOOL": False}}]},
        ]
    )

    async def collect() -> list[dict[str, Any]]:
        return [item async for item in _store(client).iter_children()]

    items = asyncio.run(collect())

    assert [item["chunkId"] for item in items] == ["child-1", "child-2"]
    first, second = [kwargs for name, kwargs in client.calls if name == "scan"]
    assert first["ExpressionAttributeNames"] == {"#isParent": "isParent"}
    assert first["ExpressionAttributeValues"] == {":false": {"BOOL": False}}
    assert second["ExclusiveStartKey"] == {"PK": {"S": "C#child-1"}}


def test_mark_indexed_uses_the_indexing_lifecycle_guard() -> None:
    client = FakeClient()

    marked = asyncio.run(_documents(client).mark_indexed(DOC_ID, VERSION, at=_now()))

    assert marked is True
    _, kwargs = client.calls[0]
    condition = kwargs["ConditionExpression"]
    assert "#status = :indexing" in condition
    assert "#version = :version" in condition
    assert "#archived = :false" in condition
    assert kwargs["UpdateExpression"].startswith("SET #status = :indexed")
    assert "#reindexPending = :false" in kwargs["UpdateExpression"]
    assert kwargs["ExpressionAttributeValues"][":indexing"] == {"S": "INDEXING"}


def test_a_losing_mark_indexed_guard_returns_false() -> None:
    client = FakeClient(update_error=client_error("ConditionalCheckFailedException", 400))

    assert asyncio.run(_documents(client).mark_indexed(DOC_ID, VERSION, at=_now())) is False


def test_a_documents_store_error_is_transient() -> None:
    client = FakeClient(update_error=client_error("InternalError"))

    with pytest.raises(TransientError):
        asyncio.run(_documents(client).mark_indexed(DOC_ID, VERSION, at=_now()))
