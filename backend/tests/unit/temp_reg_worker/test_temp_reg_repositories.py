from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import DocumentStatus, FileProcessedEvent, ProcessingStep, StepDone
from rag.temp_reg_worker.models import DocumentInfo
from rag.temp_reg_worker.repositories.artifacts import ProcessedArtifactRepository
from rag.temp_reg_worker.repositories.audit import PromotionAuditRepository, audit_key
from rag.temp_reg_worker.repositories.documents import ProcessingDocumentsRepository
from rag.temp_reg_worker.repositories.events import (
    EVENT_DETAIL_TYPE,
    EVENT_SOURCE,
    ProcessedEventRepository,
)
from rag.temp_reg_worker.repositories.queue import ORCHESTRATOR_QUEUE, OrchestratorQueueRepository


class FakeBody:
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.closed = False

    async def read(self) -> bytes:
        return self._content

    def close(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(  # noqa: PLR0913 - a fake boto client with one switch per call
        self,
        *,
        get_body: bytes | None = None,
        get_item: dict[str, Any] | None = None,
        head_error: Exception | None = None,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
        update_error: Exception | None = None,
        put_events_response: dict[str, Any] | None = None,
    ) -> None:
        self.get_body = get_body
        self.get_item_response = get_item or {}
        self.head_error = head_error
        self.get_error = get_error
        self.put_error = put_error
        self.update_error = update_error
        self.put_events_response = put_events_response or {"FailedEntryCount": 0}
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

    async def put_events(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_events", kwargs))
        if self.get_error is not None:
            raise self.get_error
        return self.put_events_response

    async def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("send_message", kwargs))
        if self.put_error is not None:
            raise self.put_error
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


def _artifacts(client: FakeClient) -> ProcessedArtifactRepository:
    return ProcessedArtifactRepository(
        FakeSession(client),  # type: ignore[arg-type]
        source_bucket="rag-temp-chunks",
        processed_bucket="rag-processed",
    )


def _documents(client: FakeClient) -> ProcessingDocumentsRepository:
    return ProcessingDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-documents",
    )


def _audit(client: FakeClient) -> PromotionAuditRepository:
    return PromotionAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def _events(client: FakeClient, bus_name: str = "") -> ProcessedEventRepository:
    return ProcessedEventRepository(FakeSession(client), bus_name)  # type: ignore[arg-type]


def _queue(client: FakeClient) -> OrchestratorQueueRepository:
    return OrchestratorQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "http://sqs/rag-orchestrator.fifo",
    )


def _document_item() -> dict[str, Any]:
    serializer = TypeSerializer()
    values = {
        "docId": "doc-1",
        "version": 1,
        "tenant": "acme",
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
        "status": "REDACTING",
        "archived": False,
    }
    return {name: serializer.serialize(value) for name, value in values.items()}


def test_get_source_reads_the_temporary_bucket() -> None:
    client = FakeClient(get_body=b"chunks")

    assert asyncio.run(_artifacts(client).get_source("pii/doc-1/1/chunks.json")) == b"chunks"
    assert client.calls[0][1] == {
        "Bucket": "rag-temp-chunks",
        "Key": "pii/doc-1/1/chunks.json",
    }
    assert client.body.closed is True


def test_get_source_completes_when_close_is_synchronous() -> None:
    client = FakeClient(get_body=b"chunks")

    data = asyncio.run(_artifacts(client).get_source("pii/doc-1/1/chunks.json"))

    assert data == b"chunks"
    assert client.body.closed is True


def test_get_source_missing_object_is_permanent_not_found() -> None:
    client = FakeClient(get_error=client_error("NoSuchKey", 404))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(_artifacts(client).get_source("missing"))

    assert caught.value.code is ErrorCode.NOT_FOUND


def test_put_processed_writes_the_processed_bucket() -> None:
    client = FakeClient()

    asyncio.run(_artifacts(client).put_processed("processed/acme/doc-1/v1/chunks.json", b"{}"))

    name, kwargs = client.calls[0]
    assert name == "put_object"
    assert kwargs["Bucket"] == "rag-processed"
    assert kwargs["Key"] == "processed/acme/doc-1/v1/chunks.json"
    assert kwargs["ContentType"] == "application/json"


def test_documents_get_deserialises_the_metadata() -> None:
    client = FakeClient(get_item={"Item": _document_item()})

    document = asyncio.run(_documents(client).get("doc-1", 1))

    assert document == DocumentInfo(
        doc_id="doc-1",
        version=1,
        tenant="acme",
        acl_groups=("/acme/geneva",),
        doc_class="regulated",
        status=DocumentStatus.REDACTING,
        archived=False,
    )


def test_documents_get_absent_item_is_none() -> None:
    assert asyncio.run(_documents(FakeClient(get_item={})).get("doc-1", 1)) is None


def test_mark_processed_is_conditional() -> None:
    client = FakeClient()
    document = DocumentInfo(
        doc_id="doc-1",
        version=1,
        tenant="acme",
        acl_groups=("/acme/geneva",),
        doc_class="regulated",
        status=DocumentStatus.REDACTING,
        archived=False,
    )

    marked = asyncio.run(_documents(client).mark_processed(document, at=_now()))

    assert marked is True
    _, kwargs = client.calls[0]
    assert "#status <> :quarantined" in kwargs["ConditionExpression"]
    assert kwargs["ExpressionAttributeValues"][":status"] == {"S": "PROCESSED"}
    assert kwargs["ExpressionAttributeNames"]["#status"] == "status"


def test_mark_processed_conditional_failure_is_false() -> None:
    client = FakeClient(update_error=client_error("ConditionalCheckFailedException", 400))

    assert asyncio.run(_documents(client).mark_processed(_document(), at=_now())) is False


def test_audit_key_is_stable_per_version() -> None:
    assert audit_key("acme", "doc-1", 2) == "audit/acme/promotion/doc-1-v2.json"


def test_audit_exists_returns_false_for_a_missing_key() -> None:
    client = FakeClient(head_error=client_error("NoSuchKey", 404))

    assert asyncio.run(_audit(client).exists("acme", "doc-1", 1)) is False


def test_audit_write_uses_an_if_none_match_precondition() -> None:
    client = FakeClient()

    asyncio.run(_audit(client).write(_audit_entry()))

    _, kwargs = client.calls[0]
    assert kwargs["IfNoneMatch"] == "*"
    assert kwargs["Key"] == "audit/acme/promotion/doc-1-v1.json"


def test_audit_write_treats_a_precondition_failure_as_done() -> None:
    client = FakeClient(put_error=client_error("PreconditionFailed", 412))

    asyncio.run(_audit(client).write(_audit_entry()))


def test_audit_write_failure_is_transient() -> None:
    client = FakeClient(put_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_audit(client).write(_audit_entry()))


def test_event_publish_uses_the_default_bus_when_unset() -> None:
    client = FakeClient()

    asyncio.run(_events(client).publish(_event()))

    _, kwargs = client.calls[0]
    entry = kwargs["Entries"][0]
    assert "EventBusName" not in entry
    assert entry["Source"] == EVENT_SOURCE
    assert entry["DetailType"] == EVENT_DETAIL_TYPE
    assert json.loads(entry["Detail"])["manifestKey"].endswith("manifest.json")


def test_event_publish_uses_the_configured_bus() -> None:
    client = FakeClient()

    asyncio.run(_events(client, "rag-events").publish(_event()))

    _, kwargs = client.calls[0]
    assert kwargs["Entries"][0]["EventBusName"] == "rag-events"


def test_event_publish_failed_entry_is_transient() -> None:
    client = FakeClient(put_events_response={"FailedEntryCount": 1})

    with pytest.raises(TransientError):
        asyncio.run(_events(client).publish(_event()))


def test_queue_send_sets_group_dedup_and_attributes() -> None:
    client = FakeClient()

    asyncio.run(_queue(client).send(_step_done()))

    _, kwargs = client.calls[0]
    assert kwargs["MessageGroupId"] == "doc-1"
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:PROMOTE"
    assert kwargs["MessageAttributes"]["Authorization"] == {
        "DataType": "String",
        "StringValue": "Bearer svc-token",
    }


def _now() -> datetime:
    return datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


def _document() -> DocumentInfo:
    return DocumentInfo(
        doc_id="doc-1",
        version=1,
        tenant="acme",
        acl_groups=("/acme/geneva",),
        doc_class="regulated",
        status=DocumentStatus.REDACTING,
        archived=False,
    )


def _audit_entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="promotion",
        outcome="ok",
        doc_id="doc-1",
        doc_version=1,
        counts={"promoted": 1},
        occurred_at=_now(),
    )


def _event() -> FileProcessedEvent:
    return FileProcessedEvent(
        docId="doc-1",
        version=1,
        tenant="acme",
        manifestKey="processed/acme/doc-1/v1/manifest.json",
        chunkCount=2,
        processedAt="2026-12-04T10:00:00Z",
    )


def _step_done() -> OutgoingMessage:
    return OutgoingMessage(
        queue=ORCHESTRATOR_QUEUE,
        body=StepDone(
            docId="doc-1",
            version=1,
            step=ProcessingStep.PROMOTE,
            outcome="succeeded",
            outputKey="processed/acme/doc-1/v1/manifest.json",
        ),
        group_id="doc-1",
        dedup_id="doc-1:v1:PROMOTE",
        attributes={"Authorization": "Bearer svc-token"},
    )
