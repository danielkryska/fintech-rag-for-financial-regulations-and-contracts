from __future__ import annotations

import asyncio

import pytest
from orchestrator_fakes import NOW, FakeClient, FakeSession, client_error

from rag.commons.errors import TransientError
from rag.commons.uow import AuditEntry
from rag.orchestrator.repositories.audit import AuditRepository, audit_key


def _repository(client: FakeClient) -> AuditRepository:
    return AuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def test_quarantine_key_is_stable_per_document_version() -> None:
    entry = AuditEntry(
        tenant="acme",
        stage="quarantine",
        outcome="failed",
        doc_id="doc-1",
        doc_version=1,
        reason_code="PDF_ENCRYPTED",
        occurred_at=NOW,
    )

    assert audit_key(entry) == "audit/acme/quarantine/doc-1-v1.json"


def test_processing_key_is_timestamped_and_ordered() -> None:
    entry = AuditEntry(
        tenant="acme",
        stage="processing",
        outcome="ok",
        doc_id="doc-1",
        doc_version=1,
        occurred_at=NOW,
    )

    assert audit_key(entry) == "audit/acme/processing/20261202T100000000000Z-doc-1-v1.json"


def test_write_is_create_only_and_412_is_success() -> None:
    client = FakeClient(put_error=client_error("PreconditionFailed", 412))
    entry = AuditEntry(
        tenant="acme",
        stage="quarantine",
        outcome="failed",
        doc_id="doc-1",
        doc_version=1,
        occurred_at=NOW,
    )

    asyncio.run(_repository(client).write(entry))

    _, kwargs = client.calls[0]
    assert kwargs["Key"] == "audit/acme/quarantine/doc-1-v1.json"
    assert kwargs["IfNoneMatch"] == "*"


def test_write_failure_is_transient() -> None:
    client = FakeClient(put_error=client_error("InternalError", 500))
    entry = AuditEntry(tenant="acme", stage="quarantine", outcome="failed", occurred_at=NOW)

    with pytest.raises(TransientError):
        asyncio.run(_repository(client).write(entry))
