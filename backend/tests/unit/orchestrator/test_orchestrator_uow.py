from __future__ import annotations

import asyncio

import pytest
from orchestrator_fakes import NOW, RecordingAudit, RecordingQueue

from rag.commons.errors import ErrorCode, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.orchestrator.uow import OrchestratorUnitOfWork


def _message() -> OutgoingMessage:
    return OutgoingMessage(
        queue="rag-pdf.fifo",
        body={"docId": "doc-1"},
        group_id="doc-1",
        dedup_id="doc-1:v1:EXTRACT",
    )


def test_commit_sends_each_message_then_writes_the_audit_entry() -> None:
    queue = RecordingQueue()
    audit = RecordingAudit()
    unit = OrchestratorUnitOfWork(queue, audit)  # type: ignore[arg-type]
    unit.add_message(_message())
    unit.add_audit(AuditEntry(tenant="acme", stage="processing", occurred_at=NOW))

    asyncio.run(unit.commit())

    assert len(queue.messages) == 1
    assert len(audit.entries) == 1


def test_commit_is_idempotent() -> None:
    queue = RecordingQueue()
    audit = RecordingAudit()
    unit = OrchestratorUnitOfWork(queue, audit)  # type: ignore[arg-type]
    unit.add_message(_message())

    asyncio.run(unit.commit())
    asyncio.run(unit.commit())

    assert len(queue.messages) == 1


def test_queue_failure_stops_the_commit_before_the_audit_write() -> None:
    queue = RecordingQueue(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "sqs down"))
    audit = RecordingAudit()
    unit = OrchestratorUnitOfWork(queue, audit)  # type: ignore[arg-type]
    unit.add_message(_message())
    unit.add_audit(AuditEntry(tenant="acme", stage="processing", occurred_at=NOW))

    with pytest.raises(TransientError):
        asyncio.run(unit.commit())

    assert audit.entries == []
    assert unit.committed is False


def test_rollback_discards_messages_and_audit() -> None:
    unit = OrchestratorUnitOfWork(RecordingQueue(), RecordingAudit())  # type: ignore[arg-type]
    unit.add_message(_message())
    unit.add_audit(AuditEntry(tenant="acme", stage="processing", occurred_at=NOW))

    asyncio.run(unit.rollback())

    assert unit.outgoing_messages == ()
    assert unit.audit_entries == ()
