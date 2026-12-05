from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import AuditEntry
from rag.pii_worker.repositories.audit import PiiAuditRepository, audit_key


def _client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "PutObject",
    )


class FakeClient:
    def __init__(self, *, put_error: Exception | None = None) -> None:
        self.put_error = put_error
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.put_error is not None:
            raise self.put_error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _repository(client: FakeClient) -> PiiAuditRepository:
    return PiiAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="redaction",
        outcome="ok",
        doc_id="doc-1",
        doc_version=1,
        counts={"Person": 1, "inReview": 0, "chunks": 1},
    )


def test_the_audit_key_is_one_per_document_version() -> None:
    assert audit_key("acme", "doc-1", 3) == "audit/acme/redaction/doc-1-v3.json"


def test_write_uses_the_one_shot_redaction_key() -> None:
    client = FakeClient()

    asyncio.run(_repository(client).write(_entry()))

    kwargs = client.calls[0]
    assert kwargs["Bucket"] == "rag-audit"
    assert kwargs["Key"] == "audit/acme/redaction/doc-1-v1.json"
    assert kwargs["IfNoneMatch"] == "*"
    assert kwargs["ContentType"] == "application/json"
    body = json.loads(kwargs["Body"])
    assert body["stage"] == "redaction"
    assert body["docId"] == "doc-1"
    assert body["counts"] == {"Person": 1, "inReview": 0, "chunks": 1}


def test_a_precondition_failure_is_a_no_op() -> None:
    client = FakeClient(put_error=_client_error("PreconditionFailed", 412))

    asyncio.run(_repository(client).write(_entry()))

    assert len(client.calls) == 1


def test_another_client_error_is_transient() -> None:
    client = FakeClient(put_error=_client_error("InternalError", 500))

    with pytest.raises(TransientError) as caught:
        asyncio.run(_repository(client).write(_entry()))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE
