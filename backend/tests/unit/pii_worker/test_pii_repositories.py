from __future__ import annotations

import asyncio
from typing import Any

import pytest
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.contracts.dtos import ProcessingStep, StepDone
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.queue import ORCHESTRATOR_QUEUE, OrchestratorQueueRepository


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


def _store(client: FakeClient) -> ArtifactStoreRepository:
    return ArtifactStoreRepository(FakeSession(client), "rag-temp-chunks")  # type: ignore[arg-type]


def test_get_reads_the_object_and_closes_the_body() -> None:
    client = FakeClient(get_body=b"{}")

    data = asyncio.run(_store(client).get("extract/doc-1/1/chunks.json"))

    assert data == b"{}"
    assert client.calls[0][1] == {
        "Bucket": "rag-temp-chunks",
        "Key": "extract/doc-1/1/chunks.json",
    }
    assert client.body.closed is True


def test_get_completes_when_close_is_synchronous() -> None:
    client = FakeClient(get_body=b"{}")

    data = asyncio.run(_store(client).get("extract/doc-1/1/chunks.json"))

    assert data == b"{}"
    assert client.body.closed is True


def test_get_missing_object_is_permanent_not_found() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(_store(FakeClient(get_error=client_error("NoSuchKey", 404))).get("missing"))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_get_failure_is_transient() -> None:
    with pytest.raises(TransientError):
        asyncio.run(_store(FakeClient(get_error=client_error("InternalError", 500))).get("key"))


def test_exists_is_false_when_the_key_is_absent() -> None:
    client = FakeClient(head_error=client_error("NoSuchKey", 404))

    assert asyncio.run(_store(client).exists("pii/doc-1/1/chunks.json")) is False


def test_put_writes_json_to_the_pii_prefix() -> None:
    client = FakeClient()

    asyncio.run(_store(client).put("pii/doc-1/1/chunks.json", b"{}"))

    name, kwargs = client.calls[0]
    assert name == "put_object"
    assert kwargs["Bucket"] == "rag-temp-chunks"
    assert kwargs["Key"] == "pii/doc-1/1/chunks.json"
    assert kwargs["ContentType"] == "application/json"


def _done() -> OutgoingMessage:
    return OutgoingMessage(
        queue=ORCHESTRATOR_QUEUE,
        body=StepDone(
            docId="doc-1",
            version=1,
            step=ProcessingStep.REDACT,
            outcome="succeeded",
            outputKey="pii/doc-1/1/chunks.json",
        ),
        group_id="doc-1",
        dedup_id="doc-1:v1:REDACT",
        attributes={"Authorization": "Bearer svc-token"},
    )


def test_queue_send_sets_group_dedup_and_attributes() -> None:
    client = FakeClient()
    queue = OrchestratorQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "http://sqs/rag-orchestrator.fifo",
    )

    asyncio.run(queue.send(_done()))

    name, kwargs = client.calls[0]
    assert name == "send_message"
    assert kwargs["QueueUrl"] == "http://sqs/rag-orchestrator.fifo"
    assert kwargs["MessageGroupId"] == "doc-1"
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:REDACT"
    assert kwargs["MessageAttributes"]["Authorization"] == {
        "DataType": "String",
        "StringValue": "Bearer svc-token",
    }


def test_queue_unconfigured_url_is_a_configuration_error() -> None:
    queue = OrchestratorQueueRepository(FakeSession(FakeClient()), "")  # type: ignore[arg-type]

    with pytest.raises(PermanentError) as caught:
        asyncio.run(queue.send(_done()))

    assert caught.value.code is ErrorCode.CONFIGURATION
