from __future__ import annotations

import asyncio
from typing import Any

import pytest
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.contracts.dtos import ProcessingStep, StepDone
from rag.pdf_worker.repositories.extract_store import ExtractStoreRepository
from rag.pdf_worker.repositories.queue import ORCHESTRATOR_QUEUE, OrchestratorQueueRepository
from rag.pdf_worker.repositories.raw_documents import RawDocumentsRepository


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
        head_error: Exception | None = None,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
        send_error: Exception | None = None,
    ) -> None:
        self.get_body = get_body
        self.head_error = head_error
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

    async def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("head_object", kwargs))
        if self.head_error is not None:
            raise self.head_error
        return {}

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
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


def _raw(client: FakeClient) -> RawDocumentsRepository:
    return RawDocumentsRepository(FakeSession(client), "rag-raw-docs")  # type: ignore[arg-type]


def _store(client: FakeClient) -> ExtractStoreRepository:
    return ExtractStoreRepository(FakeSession(client), "rag-temp-chunks")  # type: ignore[arg-type]


def _queue(client: FakeClient, url: str = "http://sqs/rag-orchestrator.fifo") -> Any:
    return OrchestratorQueueRepository(FakeSession(client), url)  # type: ignore[arg-type]


def test_raw_get_reads_the_object_and_closes_the_body() -> None:
    client = FakeClient(get_body=b"%PDF-1.4")

    data = asyncio.run(_raw(client).get("raw/acme/doc-1/1/policy.pdf"))

    assert data == b"%PDF-1.4"
    assert client.calls[0][1] == {
        "Bucket": "rag-raw-docs",
        "Key": "raw/acme/doc-1/1/policy.pdf",
    }
    assert client.body.closed is True


def test_raw_get_completes_when_close_is_synchronous() -> None:
    client = FakeClient(get_body=b"%PDF-1.4")

    data = asyncio.run(_raw(client).get("raw/acme/doc-1/1/policy.pdf"))

    assert data == b"%PDF-1.4"
    assert client.body.closed is True


def test_raw_missing_object_is_permanent_not_found() -> None:
    client = FakeClient(get_error=client_error("NoSuchKey", 404))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_raw(client).get("raw/acme/doc-1/1/policy.pdf"))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_raw_failure_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_raw(client).get("raw/acme/doc-1/1/policy.pdf"))


def test_store_exists_is_false_when_the_key_is_absent() -> None:
    client = FakeClient(head_error=client_error("NoSuchKey", 404))

    assert asyncio.run(_store(client).exists("extract/doc-1/1/chunks.json")) is False


def test_store_exists_is_true_for_a_head_success() -> None:
    assert asyncio.run(_store(FakeClient()).exists("extract/doc-1/1/chunks.json")) is True


def test_store_exists_failure_is_transient() -> None:
    client = FakeClient(head_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_store(client).exists("extract/doc-1/1/chunks.json"))


def test_store_put_writes_json_with_the_right_key() -> None:
    client = FakeClient()

    asyncio.run(_store(client).put("extract/doc-1/1/chunks.json", b"{}"))

    name, kwargs = client.calls[0]
    assert name == "put_object"
    assert kwargs["Bucket"] == "rag-temp-chunks"
    assert kwargs["Key"] == "extract/doc-1/1/chunks.json"
    assert kwargs["ContentType"] == "application/json"


def test_store_put_failure_is_transient() -> None:
    client = FakeClient(put_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_store(client).put("extract/doc-1/1/chunks.json", b"{}"))


def _done() -> OutgoingMessage:
    return OutgoingMessage(
        queue=ORCHESTRATOR_QUEUE,
        body=StepDone(
            docId="doc-1",
            version=1,
            step=ProcessingStep.EXTRACT,
            outcome="succeeded",
            outputKey="extract/doc-1/1/chunks.json",
        ),
        group_id="doc-1",
        dedup_id="doc-1:v1:EXTRACT",
        attributes={"Authorization": "Bearer svc-token"},
    )


def test_queue_send_sets_group_dedup_and_attributes() -> None:
    client = FakeClient()

    asyncio.run(_queue(client).send(_done()))

    name, kwargs = client.calls[0]
    assert name == "send_message"
    assert kwargs["QueueUrl"] == "http://sqs/rag-orchestrator.fifo"
    assert kwargs["MessageGroupId"] == "doc-1"
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:EXTRACT"
    assert kwargs["MessageAttributes"]["Authorization"] == {
        "DataType": "String",
        "StringValue": "Bearer svc-token",
    }


def test_queue_unconfigured_url_is_a_configuration_error() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(_queue(FakeClient(), url="").send(_done()))

    assert caught.value.code is ErrorCode.CONFIGURATION


def test_queue_send_failure_is_transient() -> None:
    with pytest.raises(TransientError):
        asyncio.run(_queue(FakeClient(send_error=client_error("InternalError", 500))).send(_done()))
