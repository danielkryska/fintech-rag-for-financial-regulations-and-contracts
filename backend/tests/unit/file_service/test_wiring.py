from __future__ import annotations

import asyncio

from fakes import NOW, FakeQueue

from rag.commons.messaging import OutgoingMessage
from rag.commons.settings import Settings
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import ProcessingStep, StepDone
from rag.file_service.app import build_application
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.queue import ORCHESTRATOR_QUEUE
from rag.file_service.uow import FileServiceUnitOfWork


class RecordingAudit(AuditRepository):
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    async def write(self, entry: AuditEntry) -> None:
        self.entries.append(entry)


def test_build_application_wires_without_network_calls() -> None:
    settings = Settings(
        service_name="rag-file-service-test",
        documents_table="rag-documents-test",
        raw_docs_bucket="rag-raw-docs-test",
        audit_bucket="rag-audit-test",
        aws_endpoint_url="http://localhost:4566",
        keycloak_url="http://localhost:8080",
    )

    application = build_application(settings)

    assert application.dispatcher is not None
    assert application.registration is not None


def test_unit_of_work_commits_every_audit_entry_once() -> None:
    audit = RecordingAudit()
    unit_of_work = FileServiceUnitOfWork(audit)
    unit_of_work.add_audit(
        AuditEntry(
            tenant="acme",
            stage="archive",
            outcome="ok",
            doc_id="doc-1",
            occurred_at=NOW,
        )
    )

    asyncio.run(unit_of_work.commit())
    asyncio.run(unit_of_work.commit())

    assert len(audit.entries) == 1


def test_unit_of_work_rollback_writes_nothing() -> None:
    audit = RecordingAudit()
    unit_of_work = FileServiceUnitOfWork(audit)
    unit_of_work.add_audit(AuditEntry(tenant="acme", stage="upload", occurred_at=NOW))

    asyncio.run(unit_of_work.rollback())

    assert audit.entries == []


def test_unit_of_work_sends_queued_messages_once() -> None:
    audit = RecordingAudit()
    queue = FakeQueue()
    unit_of_work = FileServiceUnitOfWork(audit, queue)
    unit_of_work.add_message(
        OutgoingMessage(
            queue=ORCHESTRATOR_QUEUE,
            body=StepDone(
                docId="doc-1",
                version=1,
                step=ProcessingStep.REGISTER,
                outcome="succeeded",
            ),
            group_id="doc-1",
            dedup_id="doc-1:v1:REGISTER",
        )
    )

    asyncio.run(unit_of_work.commit())
    asyncio.run(unit_of_work.commit())

    assert len(queue.messages) == 1
    assert queue.messages[0].dedup_id == "doc-1:v1:REGISTER"
