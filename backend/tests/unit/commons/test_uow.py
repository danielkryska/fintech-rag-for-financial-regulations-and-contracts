"""Unit of work collects audit entries and outgoing messages per message."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry, UnitOfWork


class RecordingUnitOfWork(UnitOfWork):
    def __init__(self) -> None:
        super().__init__()
        self.commit_calls = 0
        self.last_audit_count = 0
        self.last_message_count = 0

    async def _commit(self) -> None:
        self.commit_calls += 1
        self.last_audit_count = len(self.audit_entries)
        self.last_message_count = len(self.outgoing_messages)


def test_audit_entry_uses_camel_case_aliases() -> None:
    entry = AuditEntry(
        tenant="acme",
        stage="registered",
        outcome="ok",
        doc_id="doc-1",
        counts={"chunks": 3},
    )

    dumped = entry.model_dump(by_alias=True, mode="json")
    assert dumped["docId"] == "doc-1"
    assert dumped["counts"] == {"chunks": 3}


def test_audit_entry_rejects_pii_fields() -> None:
    with pytest.raises(ValidationError):
        AuditEntry(tenant="acme", stage="redacted", outcome="ok", question="secret")


def test_audit_entry_rejects_deny_listed_count_keys() -> None:
    with pytest.raises(ValidationError):
        AuditEntry(tenant="acme", stage="redacted", outcome="ok", counts={"text": 1})


def test_audit_entry_rejects_negative_counts() -> None:
    with pytest.raises(ValidationError):
        AuditEntry(tenant="acme", stage="redacted", outcome="ok", counts={"chunks": -1})


def test_uow_collects_state_and_commits_once() -> None:
    async def run() -> RecordingUnitOfWork:
        uow = RecordingUnitOfWork()
        uow.add_audit(AuditEntry(tenant="acme", stage="registered", outcome="ok"))
        uow.add_message(
            OutgoingMessage(
                queue="rag-orchestrator.fifo",
                body={"docId": "doc-1"},
                group_id="doc-1",
                dedup_id="doc-1:v1:registered",
            )
        )
        await uow.commit()
        await uow.commit()
        return uow

    uow = asyncio.run(run())

    assert uow.commit_calls == 1
    assert uow.last_audit_count == 1
    assert uow.last_message_count == 1


def test_rollback_discards_collected_state() -> None:
    async def run() -> RecordingUnitOfWork:
        uow = RecordingUnitOfWork()
        uow.add_audit(AuditEntry(tenant="acme", stage="failed", outcome="failed"))
        uow.add_message(OutgoingMessage(queue="q", body={"docId": "doc-1"}))
        await uow.rollback()
        return uow

    uow = asyncio.run(run())

    assert uow.audit_entries == ()
    assert uow.outgoing_messages == ()
    assert uow.commit_calls == 0


def test_commit_failure_does_not_mark_committed() -> None:
    class FailingUnitOfWork(UnitOfWork):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        async def _commit(self) -> None:
            self.calls += 1
            raise RuntimeError("write failed")

    async def run() -> FailingUnitOfWork:
        uow = FailingUnitOfWork()
        with pytest.raises(RuntimeError):
            await uow.commit()
        with pytest.raises(RuntimeError):
            await uow.commit()
        return uow

    uow = asyncio.run(run())

    assert uow.calls == 2
