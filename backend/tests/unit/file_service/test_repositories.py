from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from botocore.exceptions import ClientError
from fakes import NOW, SHA, make_processing_record, make_record

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import (
    DocumentStatus,
    FileStatus,
    ProcessingJob,
    ProcessingStep,
    StepDone,
)
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.processing import ProcessingRepository
from rag.file_service.repositories.queue import (
    ORCHESTRATOR_QUEUE,
    PDF_QUEUE,
    OrchestratorQueueRepository,
    RoutingQueueRepository,
)
from rag.file_service.repositories.raw_documents import RawDocumentsRepository


def _client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeBody:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)
        self.closed = False

    async def read(self, size: int) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

    def close(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(  # noqa: PLR0913 - one injection point for every fake operation
        self,
        *,
        put_error: Exception | None = None,
        update_error: Exception | None = None,
        query_responses: list[dict[str, Any]] | None = None,
        head_response: dict[str, Any] | None = None,
        head_error: Exception | None = None,
        get_response: dict[str, Any] | None = None,
        get_error: Exception | None = None,
        send_error: Exception | None = None,
    ) -> None:
        self.put_error = put_error
        self.update_error = update_error
        self.query_responses = list(query_responses or [])
        self.head_response = head_response
        self.head_error = head_error
        self.get_response = get_response
        self.get_error = get_error
        self.send_error = send_error
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.presign_calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_item", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("update_item", kwargs))
        if self.update_error is not None:
            raise self.update_error
        return {}

    async def query(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("query", kwargs))
        return self.query_responses.pop(0)

    async def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("head_object", kwargs))
        if self.head_error is not None:
            raise self.head_error
        return self.head_response or {}

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def generate_presigned_url(
        self,
        operation: str,
        *,
        Params: dict[str, Any],
        ExpiresIn: int,
    ) -> str:
        self.presign_calls.append(
            {"operation": operation, "params": Params, "expires_in": ExpiresIn}
        )
        return f"https://s3.test/{Params['Key']}?sig=1"

    async def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_object", kwargs))
        if self.get_error is not None:
            raise self.get_error
        return self.get_response or {"Body": FakeBody([])}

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


def _documents(client: FakeClient) -> DocumentsRepository:
    return DocumentsRepository(FakeSession(client), "rag-documents")  # type: ignore[arg-type]


def test_item_shape_uses_the_documented_keys_and_round_trips() -> None:
    record = make_record()
    repository = _documents(FakeClient())

    item = repository.to_item(record)
    parsed = repository.from_item(item)

    assert item["PK"] == {"S": "doc-1"}
    assert item["SK"] == {"S": "v1"}
    assert item["GSI1PK"] == {"S": "acme"}
    assert item["GSI1SK"] == {"S": "2026-12-02T10:00:00Z"}
    assert item["archived"] == {"BOOL": False}
    assert item["attempts"] == {"N": "0"}
    assert item["startedAt"] == {"NULL": True}
    assert item["reindexPending"] == {"BOOL": False}
    assert parsed == record


def test_item_round_trips_the_reindex_pending_flag() -> None:
    record = make_record(reindex_pending=True)
    repository = _documents(FakeClient())

    item = repository.to_item(record)
    parsed = repository.from_item(item)

    assert item["reindexPending"] == {"BOOL": True}
    assert parsed.reindex_pending is True


def test_update_and_mark_indexing_is_one_conditional_write() -> None:
    client = FakeClient()
    record = make_record(
        filename="renamed.pdf",
        doc_class="client",
        acl_groups=("/acme/zurich",),
        status=DocumentStatus.INDEXING,
        reindex_pending=True,
    )

    written = asyncio.run(
        _documents(client).update_and_mark_indexing(
            record,
            previous_acl_groups=("/acme/geneva",),
            previous_doc_class="regulated",
            previous_updated_at=NOW,
            expected_version=1,
        )
    )

    assert written is True
    assert len(client.calls) == 1
    operation, kwargs = client.calls[0]
    assert operation == "update_item"
    update = kwargs["UpdateExpression"]
    condition = kwargs["ConditionExpression"]
    values = kwargs["ExpressionAttributeValues"]
    assert "#status = :status" in update
    assert "#reindexPending = :reindexPending" in update
    assert "#filename = :filename" in update
    assert "#docClass = :docClass" in update
    assert "#aclGroups = :aclGroups" in update
    assert "#status = :indexed" in condition
    assert "#aclGroups = :prevAclGroups" in condition
    assert "#docClass = :prevDocClass" in condition
    assert "#updatedAt = :prevUpdatedAt" in condition
    assert "#archived = :false" in condition
    assert values[":status"] == {"S": "INDEXING"}
    assert values[":reindexPending"] == {"BOOL": True}
    assert values[":prevAclGroups"] == {"L": [{"S": "/acme/geneva"}]}
    assert values[":prevDocClass"] == {"S": "regulated"}
    assert values[":prevUpdatedAt"] == {"S": "2026-12-02T10:00:00Z"}
    assert values[":version"] == {"N": "1"}


def test_update_and_mark_indexing_losing_guard_returns_false() -> None:
    client = FakeClient(update_error=_client_error("ConditionalCheckFailedException", 400))

    written = asyncio.run(
        _documents(client).update_and_mark_indexing(
            make_record(status=DocumentStatus.INDEXING, reindex_pending=True),
            previous_acl_groups=("/acme/geneva",),
            previous_doc_class="regulated",
            previous_updated_at=NOW,
            expected_version=1,
        )
    )

    assert written is False


def test_restore_indexed_is_conditional_on_the_pending_flag() -> None:
    client = FakeClient()
    record = make_record(
        acl_groups=("/acme/zurich",),
        doc_class="client",
        status=DocumentStatus.INDEXING,
        reindex_pending=True,
    )

    restored = asyncio.run(
        _documents(client).restore_indexed(
            record,
            previous_acl_groups=("/acme/geneva",),
            previous_doc_class="regulated",
        )
    )

    assert restored is True
    _, kwargs = client.calls[0]
    assert "#status = :indexing" in kwargs["ConditionExpression"]
    assert "#reindexPending = :true" in kwargs["ConditionExpression"]
    assert "#reindexPending = :false" in kwargs["UpdateExpression"]
    assert "#aclGroups = :prevAclGroups" in kwargs["UpdateExpression"]
    assert "#docClass = :prevDocClass" in kwargs["UpdateExpression"]
    assert kwargs["ExpressionAttributeValues"][":prevAclGroups"] == {"L": [{"S": "/acme/geneva"}]}


def test_restore_indexed_losing_guard_returns_false() -> None:
    client = FakeClient(update_error=_client_error("ConditionalCheckFailedException", 400))

    restored = asyncio.run(
        _documents(client).restore_indexed(
            make_record(status=DocumentStatus.INDEXING, reindex_pending=True),
            previous_acl_groups=("/acme/geneva",),
            previous_doc_class="regulated",
        )
    )

    assert restored is False


def test_item_round_trips_processing_progress() -> None:
    record = make_record(
        current_step=ProcessingStep.EXTRACT,
        attempts=2,
        started_at=NOW,
    )
    repository = _documents(FakeClient())

    item = repository.to_item(record)
    parsed = repository.from_item(item)

    assert item["currentStep"] == {"S": "EXTRACT"}
    assert item["attempts"] == {"N": "2"}
    assert item["startedAt"] == {"S": "2026-12-02T10:00:00Z"}
    assert parsed == record


def test_put_uses_a_create_only_condition() -> None:
    client = FakeClient()
    asyncio.run(_documents(client).put(make_record()))

    _, kwargs = client.calls[0]
    assert kwargs["ConditionExpression"] == "attribute_not_exists(PK)"
    assert kwargs["TableName"] == "rag-documents"


def test_conditional_update_failure_returns_false() -> None:
    client = FakeClient(update_error=_client_error("ConditionalCheckFailedException", 400))

    written = asyncio.run(_documents(client).mark_registered(make_record(), registered_at=NOW))

    assert written is False


def test_update_success_returns_true_and_sets_registered() -> None:
    client = FakeClient()

    written = asyncio.run(_documents(client).mark_registered(make_record(), registered_at=NOW))

    _, kwargs = client.calls[0]
    assert written is True
    assert ":toStatus" in kwargs["ExpressionAttributeValues"]
    assert kwargs["ExpressionAttributeValues"][":toStatus"] == {"S": "REGISTERED"}
    assert kwargs["ExpressionAttributeValues"][":uploading"] == {"S": "UPLOADING"}


def test_mark_archived_writes_the_flag_not_a_delete() -> None:
    client = FakeClient()

    written = asyncio.run(_documents(client).mark_archived(make_record(), archived_at=NOW))

    _, kwargs = client.calls[0]
    assert written is True
    assert "attribute_not_exists(#archived)" in kwargs["ConditionExpression"]
    assert kwargs["ExpressionAttributeValues"][":archived"] == {"BOOL": True}
    assert all(call[0] != "delete_item" for call in client.calls)


def test_query_tenant_paginates_and_returns_newest_first() -> None:
    first = make_record(doc_id="doc-1", updated_at=NOW)
    second = make_record(doc_id="doc-2", updated_at=NOW)
    repository = _documents(FakeClient())
    item_one = repository.to_item(first)
    item_two = repository.to_item(second)
    client = FakeClient(
        query_responses=[
            {"Items": [item_one], "LastEvaluatedKey": {"PK": {"S": "doc-1"}}},
            {"Items": [item_two]},
        ]
    )

    records = asyncio.run(_documents(client).query_tenant("acme"))

    assert [record.doc_id for record in records] == ["doc-1", "doc-2"]
    assert len(client.calls) == 2
    assert client.calls[0][1]["IndexName"] == "GSI1"


def test_presign_binds_pdf_type_hash_and_ttl() -> None:
    client = FakeClient()
    raw = RawDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-raw-docs",
        max_upload_bytes=52_428_800,
    )

    url = asyncio.run(
        raw.presign_put(
            object_key="raw/acme/doc-1/1/policy.pdf",
            sha256=SHA,
            content_length=100,
            ttl_seconds=900,
        )
    )

    assert url.startswith("https://s3.test/raw/acme/doc-1/1/policy.pdf")
    call = client.presign_calls[0]
    assert call["operation"] == "put_object"
    assert call["params"]["ContentType"] == "application/pdf"
    assert call["params"]["ContentLength"] == 100
    assert call["params"]["Metadata"] == {"sha256": SHA}
    assert call["expires_in"] == 900


def test_head_returns_none_for_a_missing_object() -> None:
    client = FakeClient(head_error=_client_error("NoSuchKey", 404))
    raw = RawDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-raw-docs",
        max_upload_bytes=52_428_800,
    )

    assert asyncio.run(raw.head("raw/acme/doc-1/1/policy.pdf")) is None


def test_head_reads_size_type_and_hash_metadata() -> None:
    client = FakeClient(
        head_response={
            "ContentLength": 100,
            "ContentType": "application/pdf",
            "Metadata": {"sha256": SHA},
            "ETag": '"etag-1"',
        }
    )
    raw = RawDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-raw-docs",
        max_upload_bytes=52_428_800,
    )

    info = asyncio.run(raw.head("raw/acme/doc-1/1/policy.pdf"))

    assert info is not None
    assert info.size_bytes == 100
    assert info.sha256 == SHA
    assert info.etag == "etag-1"


def _stream(raw: RawDocumentsRepository, key: str) -> list[bytes]:
    async def collect() -> list[bytes]:
        return [chunk async for chunk in raw.stream(key)]

    return asyncio.run(collect())


def test_stream_yields_chunks_and_closes_the_body() -> None:
    body = FakeBody([b"abc", b"def"])
    client = FakeClient(get_response={"Body": body})
    raw = RawDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-raw-docs",
        max_upload_bytes=52_428_800,
    )

    chunks = _stream(raw, "raw/acme/doc-1/1/policy.pdf")

    assert chunks == [b"abc", b"def"]
    assert body.closed is True
    assert client.calls[0][0] == "get_object"


def test_stream_completes_when_close_is_synchronous() -> None:
    body = FakeBody([b"abc"])
    client = FakeClient(get_response={"Body": body})
    raw = RawDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-raw-docs",
        max_upload_bytes=52_428_800,
    )

    chunks = _stream(raw, "raw/acme/doc-1/1/policy.pdf")

    assert chunks == [b"abc"]
    assert body.closed is True


def test_stream_missing_object_is_a_permanent_not_found() -> None:
    client = FakeClient(get_error=_client_error("NoSuchKey", 404))
    raw = RawDocumentsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-raw-docs",
        max_upload_bytes=52_428_800,
    )

    with pytest.raises(PermanentError) as caught:
        _stream(raw, "raw/acme/doc-1/1/policy.pdf")

    assert caught.value.code == ErrorCode.NOT_FOUND


def _step_done() -> StepDone:
    return StepDone(
        docId="doc-1",
        version=1,
        step=ProcessingStep.REGISTER,
        outcome="succeeded",
    )


def test_queue_send_sets_group_dedup_id_and_attributes() -> None:
    client = FakeClient()
    queue = OrchestratorQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "http://sqs.test/orchestrator",
    )

    asyncio.run(
        queue.send(
            OutgoingMessage(
                queue=ORCHESTRATOR_QUEUE,
                body=_step_done(),
                group_id="doc-1",
                dedup_id="doc-1:v1:REGISTER",
                attributes={"Authorization": "Bearer rag-ingest-token"},
            )
        )
    )

    _, kwargs = client.calls[0]
    assert kwargs["QueueUrl"] == "http://sqs.test/orchestrator"
    assert kwargs["MessageGroupId"] == "doc-1"
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:REGISTER"
    assert kwargs["MessageAttributes"]["Authorization"] == {
        "DataType": "String",
        "StringValue": "Bearer rag-ingest-token",
    }
    assert json.loads(kwargs["MessageBody"])["step"] == "REGISTER"


def test_queue_send_requires_a_configured_url() -> None:
    queue = OrchestratorQueueRepository(
        FakeSession(FakeClient()),  # type: ignore[arg-type]
        "",
    )

    with pytest.raises(PermanentError) as caught:
        asyncio.run(queue.send(OutgoingMessage(queue=ORCHESTRATOR_QUEUE, body=_step_done())))

    assert caught.value.code == ErrorCode.CONFIGURATION


def test_queue_send_failure_is_transient() -> None:
    client = FakeClient(send_error=_client_error("InternalError", 500))
    queue = OrchestratorQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "http://sqs.test/orchestrator",
    )

    with pytest.raises(TransientError):
        asyncio.run(queue.send(OutgoingMessage(queue=ORCHESTRATOR_QUEUE, body=_step_done())))


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="archive",
        outcome="ok",
        doc_id="doc-1",
        reason_code="SUPERSEDED",
        occurred_at=NOW,
    )


def test_audit_write_is_create_only_and_412_is_success() -> None:
    client = FakeClient(put_error=_client_error("PreconditionFailed", 412))
    audit = AuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]

    asyncio.run(audit.write(_entry()))

    _, kwargs = client.calls[0]
    assert kwargs["IfNoneMatch"] == "*"
    assert kwargs["Key"] == "audit/acme/archive/doc-1.json"


def test_audit_write_failure_is_transient() -> None:
    client = FakeClient(put_error=_client_error("InternalError", 500))
    audit = AuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]

    with pytest.raises(TransientError):
        asyncio.run(audit.write(_entry()))


def test_archived_status_is_not_a_document_status() -> None:
    assert "ARCHIVED" not in DocumentStatus.__members__


def _processing(client: FakeClient) -> ProcessingRepository:
    return ProcessingRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-temp-meta",
        ttl_days=7,
    )


def test_processing_item_round_trips_and_uses_the_doc_version_key() -> None:
    record = make_processing_record(
        completed_steps=(ProcessingStep.REGISTER,),
        status=FileStatus.QUARANTINED,
    )
    repository = _processing(FakeClient())

    item = repository.to_item(record)
    parsed = repository.from_item(item)

    assert item["PK"] == {"S": "doc-1#1"}
    assert item["status"] == {"S": "QUARANTINED"}
    assert item["currentStep"] == {"NULL": True}
    assert parsed == record


def test_reset_for_retry_is_conditional_on_quarantine() -> None:
    client = FakeClient()
    record = make_processing_record(completed_steps=(ProcessingStep.REGISTER,))

    written = asyncio.run(
        _processing(client).reset_for_retry(
            record,
            step=ProcessingStep.EXTRACT,
            status=FileStatus.EXTRACTING,
            attempts=2,
            started_at=NOW,
            at=NOW,
        )
    )

    assert written is True
    _, kwargs = client.calls[0]
    assert kwargs["ConditionExpression"] == "attribute_exists(PK) AND #status = :quarantined"
    assert kwargs["ExpressionAttributeValues"][":quarantined"] == {"S": "QUARANTINED"}
    assert kwargs["ExpressionAttributeValues"][":status"] == {"S": "EXTRACTING"}
    assert kwargs["ExpressionAttributeValues"][":current"] == {"S": "EXTRACT"}
    assert kwargs["ExpressionAttributeValues"][":attempts"] == {"N": "2"}
    assert "REMOVE #reasonCode, #completedAt" in kwargs["UpdateExpression"]


def test_reset_for_retry_conditional_failure_returns_false() -> None:
    client = FakeClient(update_error=_client_error("ConditionalCheckFailedException", 400))

    written = asyncio.run(
        _processing(client).reset_for_retry(
            make_processing_record(),
            step=ProcessingStep.EXTRACT,
            status=FileStatus.EXTRACTING,
            attempts=2,
            started_at=NOW,
            at=NOW,
        )
    )

    assert written is False


def test_document_reset_is_conditional_on_quarantine() -> None:
    client = FakeClient()
    record = make_record(status=DocumentStatus.QUARANTINED, reason_code="PDF_ENCRYPTED")

    written = asyncio.run(
        _documents(client).reset_processing(
            record,
            status=DocumentStatus.EXTRACTING,
            current_step=ProcessingStep.EXTRACT,
            attempts=2,
            started_at=NOW,
            at=NOW,
        )
    )

    assert written is True
    _, kwargs = client.calls[0]
    assert "#status = :quarantined" in kwargs["ConditionExpression"]
    assert kwargs["ExpressionAttributeValues"][":status"] == {"S": "EXTRACTING"}
    assert kwargs["ExpressionAttributeValues"][":current"] == {"S": "EXTRACT"}
    assert kwargs["ExpressionAttributeValues"][":none"] == {"NULL": True}


def test_routing_queue_sends_to_the_named_queue() -> None:
    client = FakeClient()
    queue = RoutingQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        {PDF_QUEUE: "http://sqs.test/pdf"},
    )

    asyncio.run(
        queue.send(
            OutgoingMessage(
                queue=PDF_QUEUE,
                body=ProcessingJob(
                    docId="doc-1",
                    version=1,
                    tenant="acme",
                    step=ProcessingStep.EXTRACT,
                    sourceKey="raw/acme/doc-1/1/policy.pdf",
                    attempt=1,
                ),
                group_id="doc-1",
                dedup_id="doc-1:v1:EXTRACT:retry:1",
            )
        )
    )

    _, kwargs = client.calls[0]
    assert kwargs["QueueUrl"] == "http://sqs.test/pdf"
    assert kwargs["MessageGroupId"] == "doc-1"
    assert json.loads(kwargs["MessageBody"])["step"] == "EXTRACT"


def test_routing_queue_requires_a_configured_url() -> None:
    queue = RoutingQueueRepository(FakeSession(FakeClient()), {})  # type: ignore[arg-type]

    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            queue.send(
                OutgoingMessage(
                    queue=PDF_QUEUE,
                    body=ProcessingJob(
                        docId="doc-1",
                        version=1,
                        tenant="acme",
                        step=ProcessingStep.EXTRACT,
                        sourceKey="raw/acme/doc-1/1/policy.pdf",
                        attempt=1,
                    ),
                )
            )
        )

    assert caught.value.code == ErrorCode.CONFIGURATION
