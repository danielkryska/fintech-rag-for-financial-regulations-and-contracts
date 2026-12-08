from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError
from indexing_fakes import DOC_ID, EMBEDDING_MODEL, VERSION, chunk_ids, make_document

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.contracts.dtos import DocumentStatus, EmbedJob
from rag.indexing_coordinator.models import DocumentInfo
from rag.indexing_coordinator.repositories.documents import IndexingDocumentsRepository
from rag.indexing_coordinator.repositories.embedding_queue import (
    EMBEDDING_QUEUE,
    EmbeddingQueueRepository,
)
from rag.indexing_coordinator.repositories.processed_store import ProcessedStoreRepository

NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
MANIFEST_KEY = "processed/acme/doc-1/v1/manifest.json"
SERIALIZER = TypeSerializer()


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
        update_error: Exception | None = None,
        send_error: Exception | None = None,
    ) -> None:
        self.get_body = get_body
        self.get_item_response = get_item or {}
        self.get_error = get_error
        self.update_error = update_error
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

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("update_item", kwargs))
        if self.update_error is not None:
            raise self.update_error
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


def _processed(client: FakeClient) -> ProcessedStoreRepository:
    return ProcessedStoreRepository(FakeSession(client), "rag-processed")  # type: ignore[arg-type]


def _documents(client: FakeClient) -> IndexingDocumentsRepository:
    return IndexingDocumentsRepository(  # type: ignore[arg-type]
        FakeSession(client),
        "rag-documents",
    )


def _queue(client: FakeClient) -> EmbeddingQueueRepository:
    return EmbeddingQueueRepository(  # type: ignore[arg-type]
        FakeSession(client),
        "http://sqs/rag-embedding.fifo",
    )


def _manifest_bytes() -> bytes:
    return json.dumps(
        {
            "docId": DOC_ID,
            "version": VERSION,
            "tenant": "acme",
            "aclGroups": ["/acme/geneva"],
            "docClass": "regulated",
            "chunkCount": 2,
            "contentHashes": {chunk_ids(2)[0]: "a" * 64, chunk_ids(2)[1]: "b" * 64},
        }
    ).encode()


def _document_item(status: str = "PROCESSED") -> dict[str, Any]:
    values = {
        "docId": DOC_ID,
        "version": VERSION,
        "tenant": "acme",
        "status": status,
        "archived": False,
    }
    return {name: SERIALIZER.serialize(value) for name, value in values.items()}


def test_get_manifest_reads_the_processed_bucket() -> None:
    client = FakeClient(get_body=_manifest_bytes())

    manifest = asyncio.run(_processed(client).get_manifest(MANIFEST_KEY))

    assert manifest.docId == DOC_ID
    assert manifest.chunkCount == 2
    assert client.calls[0][1] == {"Bucket": "rag-processed", "Key": MANIFEST_KEY}
    assert client.body.closed is True


def test_a_missing_manifest_is_permanent_not_found() -> None:
    client = FakeClient(get_error=client_error("NoSuchKey", 404))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_processed(client).get_manifest(MANIFEST_KEY))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_an_unreadable_manifest_is_permanent_validation() -> None:
    client = FakeClient(get_body=b"not-json")

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_processed(client).get_manifest(MANIFEST_KEY))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_a_manifest_store_error_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_processed(client).get_manifest(MANIFEST_KEY))


def test_documents_get_deserialises_the_record() -> None:
    client = FakeClient(get_item={"Item": _document_item()})

    document = asyncio.run(_documents(client).get(DOC_ID, VERSION))

    assert document == DocumentInfo(
        doc_id=DOC_ID,
        version=VERSION,
        tenant="acme",
        status=DocumentStatus.PROCESSED,
        archived=False,
    )


def test_documents_get_absent_item_is_none() -> None:
    assert asyncio.run(_documents(FakeClient(get_item={})).get(DOC_ID, VERSION)) is None


def test_mark_indexing_requires_processed_and_an_unarchived_version() -> None:
    client = FakeClient()

    marked = asyncio.run(_documents(client).mark_indexing(make_document(), at=NOW))

    assert marked is True
    _, kwargs = client.calls[0]
    condition = kwargs["ConditionExpression"]
    assert "#status = :processed" in condition
    assert "#archived = :false" in condition
    assert kwargs["ExpressionAttributeValues"][":indexing"] == {"S": "INDEXING"}
    assert kwargs["UpdateExpression"].startswith("SET #status = :indexing")


def test_mark_indexed_accepts_processed_or_indexing() -> None:
    client = FakeClient()

    marked = asyncio.run(_documents(client).mark_indexed(make_document(), at=NOW))

    assert marked is True
    _, kwargs = client.calls[0]
    condition = kwargs["ConditionExpression"]
    assert "#status = :processed OR #status = :indexing" in condition
    assert kwargs["ExpressionAttributeValues"][":indexed"] == {"S": "INDEXED"}


@pytest.mark.parametrize("method", ["mark_indexing", "mark_indexed"])
def test_a_conditional_failure_returns_false(method: str) -> None:
    client = FakeClient(update_error=client_error("ConditionalCheckFailedException", 400))
    repository = _documents(client)

    result = asyncio.run(getattr(repository, method)(make_document(), at=NOW))

    assert result is False


@pytest.mark.parametrize("method", ["mark_indexing", "mark_indexed"])
def test_a_documents_store_error_is_transient(method: str) -> None:
    client = FakeClient(update_error=client_error("InternalError", 500))
    repository = _documents(client)

    with pytest.raises(TransientError):
        asyncio.run(getattr(repository, method)(make_document(), at=NOW))


def _job_message() -> OutgoingMessage:
    return OutgoingMessage(
        queue=EMBEDDING_QUEUE,
        body=EmbedJob(
            docId=DOC_ID,
            version=VERSION,
            tenant="acme",
            embeddingModel=EMBEDDING_MODEL,
            chunksKey="processed/acme/doc-1/v1/chunks.json",
            chunkIds=chunk_ids(2),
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
    assert kwargs["QueueUrl"] == "http://sqs/rag-embedding.fifo"
    assert kwargs["MessageGroupId"] == DOC_ID
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:batch1:attempt:1"
    assert kwargs["MessageAttributes"]["traceparent"] == {
        "DataType": "String",
        "StringValue": "00-trace-span-01",
    }
    assert json.loads(kwargs["MessageBody"])["batchIndex"] == 1


def test_an_unconfigured_queue_url_is_permanent_configuration() -> None:
    repository = EmbeddingQueueRepository(  # type: ignore[arg-type]
        FakeSession(FakeClient()),
        "",
    )

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.send(_job_message()))

    assert caught.value.code is ErrorCode.CONFIGURATION


def test_a_queue_error_is_transient() -> None:
    client = FakeClient(send_error=client_error("Throttling", 429))

    with pytest.raises(TransientError):
        asyncio.run(_queue(client).send(_job_message()))
