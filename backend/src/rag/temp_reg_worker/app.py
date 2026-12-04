from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.temp_reg_worker.business.worker import TempRegistrationWorker
from rag.temp_reg_worker.repositories.artifacts import ProcessedArtifactRepository
from rag.temp_reg_worker.repositories.audit import PromotionAuditRepository
from rag.temp_reg_worker.repositories.documents import ProcessingDocumentsRepository
from rag.temp_reg_worker.repositories.events import ProcessedEventRepository
from rag.temp_reg_worker.repositories.queue import OrchestratorQueueRepository
from rag.temp_reg_worker.uow import TempRegistrationUnitOfWork

UnitOfWorkFactory = Callable[[], TempRegistrationUnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    worker: TempRegistrationWorker


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    documents = ProcessingDocumentsRepository(session, settings.documents_table)
    artifacts = ProcessedArtifactRepository(
        session,
        source_bucket=settings.temp_chunks_bucket,
        processed_bucket=settings.processed_bucket,
    )
    audit = PromotionAuditRepository(session, settings.audit_bucket)
    events = ProcessedEventRepository(session, settings.processed_event_bus)
    queue = OrchestratorQueueRepository(session, settings.orchestrator_queue_url)

    def unit_of_work() -> TempRegistrationUnitOfWork:
        return TempRegistrationUnitOfWork(artifacts, queue, events, audit)

    worker = TempRegistrationWorker(documents, artifacts, audit, unit_of_work)
    return Application(worker=worker)
