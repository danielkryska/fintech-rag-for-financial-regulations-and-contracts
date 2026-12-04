from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.pii_worker.business.worker import PiiPassThroughWorker
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.queue import OrchestratorQueueRepository
from rag.pii_worker.uow import PiiWorkerUnitOfWork

UnitOfWorkFactory = Callable[[], PiiWorkerUnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    worker: PiiPassThroughWorker


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    store = ArtifactStoreRepository(session, settings.temp_chunks_bucket)
    queue = OrchestratorQueueRepository(session, settings.orchestrator_queue_url)

    def unit_of_work() -> PiiWorkerUnitOfWork:
        return PiiWorkerUnitOfWork(store, queue)

    worker = PiiPassThroughWorker(store, unit_of_work, stage=settings.pii_stage)
    return Application(worker=worker)
