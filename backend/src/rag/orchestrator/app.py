from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.commons.uow import UnitOfWork
from rag.orchestrator.business.orchestration import OrchestratorService
from rag.orchestrator.repositories.audit import AuditRepository
from rag.orchestrator.repositories.documents import ProcessingDocumentsRepository
from rag.orchestrator.repositories.processing import ProcessingRepository
from rag.orchestrator.repositories.quarantine import QuarantineRepository
from rag.orchestrator.repositories.queue import (
    PDF_QUEUE,
    PII_QUEUE,
    TEMP_REG_QUEUE,
    WorkflowQueueRepository,
)
from rag.orchestrator.uow import OrchestratorUnitOfWork

UnitOfWorkFactory = Callable[[], UnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    orchestrator: OrchestratorService


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    documents = ProcessingDocumentsRepository(session, settings.documents_table)
    processing = ProcessingRepository(
        session,
        settings.temp_meta_table,
        ttl_days=settings.temp_meta_ttl_days,
    )
    quarantine = QuarantineRepository(
        session,
        raw_bucket=settings.raw_docs_bucket,
        quarantine_bucket=settings.quarantine_bucket,
    )
    queue = WorkflowQueueRepository(
        session,
        {
            PDF_QUEUE: settings.pdf_queue_url,
            PII_QUEUE: settings.pii_queue_url,
            TEMP_REG_QUEUE: settings.temp_reg_queue_url,
        },
    )
    audit = AuditRepository(session, settings.audit_bucket)

    def unit_of_work() -> UnitOfWork:
        return OrchestratorUnitOfWork(queue, audit)

    orchestrator = OrchestratorService(
        documents,
        processing,
        quarantine,
        unit_of_work,
    )
    return Application(orchestrator=orchestrator)
