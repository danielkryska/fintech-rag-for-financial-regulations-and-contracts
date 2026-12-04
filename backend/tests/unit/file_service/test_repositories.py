from __future__ import annotations

import asyncio
from typing import Any

import pytest
from botocore.exceptions import ClientError
from fakes import NOW, SHA, make_record

from rag.commons.errors import TransientError
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import DocumentStatus, ProcessingStep
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.raw_documents import RawDocumentsRepository


def _client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeClient:
    def __init__(
        self,
        *,
        put_error: Exception | None = None,
        update_error: Exception | None = None,
        query_responses: list[dict[str, Any]] | None = None,
        head_response: dict[str, Any] | None = None,
        head_error: Exception | None = None,
    ) -> None:
        self.put_error = put_error
        self.update_error = update_error
        self.query_responses = list(query_responses or [])
        self.head_response = head_response
        self.head_error = head_error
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
    assert parsed == record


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
