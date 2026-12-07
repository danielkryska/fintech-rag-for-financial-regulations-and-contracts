from __future__ import annotations

import asyncio
import json
import struct
from typing import Any

import pytest
from botocore.exceptions import ClientError
from embedding_fakes import CHUNKS_KEY, DOC_ID, MODEL, VERSION, child_id, make_chunk_document

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.contracts.dtos import IndexWriteJob
from rag.embedding_worker.models import CacheEntry, ChunkDocument
from rag.embedding_worker.repositories.embedding_cache import (
    EmbeddingCacheRepository,
    cache_key,
    pack_vector,
    unpack_vector,
)
from rag.embedding_worker.repositories.index_writer_queue import (
    INDEX_WRITER_QUEUE,
    IndexWriterQueueRepository,
)
from rag.embedding_worker.repositories.processed_store import ProcessedChunksRepository


class FakeBody:
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.closed = False

    async def read(self) -> bytes:
        return self._content

    def close(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(
        self,
        *,
        get_body: bytes | None = None,
        get_item: dict[str, Any] | None = None,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
        send_error: Exception | None = None,
    ) -> None:
        self.get_body = get_body
        self.get_item_response = get_item or {}
        self.get_error = get_error
        self.put_error = put_error
        self.send_error = send_error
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
        if self.get_error is not None:
            raise self.get_error
        return self.get_item_response

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_item", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("send_message", kwargs))
        if self.send_error is not None:
            raise self.send_error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


def _processed(client: FakeClient) -> ProcessedChunksRepository:
    return ProcessedChunksRepository(FakeSession(client), "rag-processed")  # type: ignore[arg-type]


def _cache(client: FakeClient) -> EmbeddingCacheRepository:
    return EmbeddingCacheRepository(FakeSession(client), "rag-chunks")  # type: ignore[arg-type]


def _queue(client: FakeClient) -> IndexWriterQueueRepository:
    return IndexWriterQueueRepository(  # type: ignore[arg-type]
        FakeSession(client),
        "http://sqs/rag-index-writer.fifo",
    )


def _document_bytes() -> bytes:
    return make_chunk_document().model_dump_json(by_alias=True).encode("utf-8")


def test_get_chunks_reads_and_parses_the_processed_bucket() -> None:
    client = FakeClient(get_body=_document_bytes())

    document = asyncio.run(_processed(client).get_chunks(CHUNKS_KEY))

    assert isinstance(document, ChunkDocument)
    assert document.doc_id == DOC_ID
    assert client.calls[0][1] == {"Bucket": "rag-processed", "Key": CHUNKS_KEY}
    assert client.body.closed is True


def test_a_missing_chunk_document_is_permanent_not_found() -> None:
    client = FakeClient(get_error=client_error("NoSuchKey", 404))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_processed(client).get_chunks(CHUNKS_KEY))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_an_unreadable_chunk_document_is_permanent_validation() -> None:
    client = FakeClient(get_body=b"not-json")

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_processed(client).get_chunks(CHUNKS_KEY))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_processed_store_error_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_processed(client).get_chunks(CHUNKS_KEY))


def test_a_cache_hit_returns_the_float32_vector() -> None:
    vector = (0.25, -0.5)
    client = FakeClient(
        get_item={
            "Item": {
                "PK": {"S": cache_key(MODEL, "a" * 64)},
                "vector": {"B": pack_vector(vector)},
            }
        }
    )

    found = asyncio.run(_cache(client).get(MODEL, "a" * 64))

    assert found == vector
    _, kwargs = client.calls[0]
    assert kwargs["Key"] == {"PK": {"S": f"EMB#{MODEL}#{'a' * 64}"}}
    assert kwargs["ConsistentRead"] is True


def test_a_cache_miss_returns_none() -> None:
    assert asyncio.run(_cache(FakeClient(get_item={})).get(MODEL, "a" * 64)) is None


def test_put_writes_the_model_hash_and_binary_vector() -> None:
    client = FakeClient()
    entry = CacheEntry(embedding_model=MODEL, content_hash="b" * 64, vector=(0.25, -0.5))

    asyncio.run(_cache(client).put(entry))

    _, kwargs = client.calls[0]
    item = kwargs["Item"]
    assert item["PK"] == {"S": f"EMB#{MODEL}#{'b' * 64}"}
    assert item["embeddingModel"] == {"S": MODEL}
    assert item["contentHash"] == {"S": "b" * 64}
    assert item["dimensions"] == {"N": "2"}
    assert struct.unpack("<2f", item["vector"]["B"]) == (0.25, -0.5)


def test_a_cache_store_error_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_cache(client).get(MODEL, "a" * 64))


def test_unpack_rejects_a_truncated_vector() -> None:
    with pytest.raises(TransientError):
        unpack_vector(b"\x00\x00\x00")


def _job_message() -> OutgoingMessage:
    return OutgoingMessage(
        queue=INDEX_WRITER_QUEUE,
        body=IndexWriteJob(
            docId=DOC_ID,
            version=VERSION,
            tenant="acme",
            embeddingModel=MODEL,
            chunksKey=CHUNKS_KEY,
            manifestKey="processed/acme/doc-1/v1/manifest.json",
            chunkIds=[child_id(1)],
            batchIndex=1,
            batchCount=1,
        ),
        group_id=DOC_ID,
        dedup_id="doc-1:v1:batch1:attempt:1",
        attributes={"traceparent": "00-trace-span-01"},
    )


def test_queue_send_sets_group_dedup_and_attributes() -> None:
    client = FakeClient()

    asyncio.run(_queue(client).send(_job_message()))

    _, kwargs = client.calls[0]
    assert kwargs["QueueUrl"] == "http://sqs/rag-index-writer.fifo"
    assert kwargs["MessageGroupId"] == DOC_ID
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:batch1:attempt:1"
    assert kwargs["MessageAttributes"]["traceparent"] == {
        "DataType": "String",
        "StringValue": "00-trace-span-01",
    }
    assert json.loads(kwargs["MessageBody"])["manifestKey"].endswith("manifest.json")


def test_an_unconfigured_queue_url_is_permanent_configuration() -> None:
    repository = IndexWriterQueueRepository(FakeSession(FakeClient()), "")  # type: ignore[arg-type]

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.send(_job_message()))

    assert caught.value.code is ErrorCode.CONFIGURATION


def test_a_queue_error_is_transient() -> None:
    client = FakeClient(send_error=client_error("Throttling", 429))

    with pytest.raises(TransientError):
        asyncio.run(_queue(client).send(_job_message()))
