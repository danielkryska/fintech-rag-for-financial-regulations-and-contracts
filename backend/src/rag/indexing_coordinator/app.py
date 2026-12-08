from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.indexing_coordinator.business.coordinator import IndexingCoordinatorService
from rag.indexing_coordinator.repositories.documents import IndexingDocumentsRepository
from rag.indexing_coordinator.repositories.embedding_queue import EmbeddingQueueRepository
from rag.indexing_coordinator.repositories.processed_store import ProcessedStoreRepository
from rag.indexing_coordinator.uow import IndexingCoordinatorUnitOfWork

UnitOfWorkFactory = Callable[[], IndexingCoordinatorUnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    coordinator: IndexingCoordinatorService


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    processed = ProcessedStoreRepository(session, settings.processed_bucket)
    documents = IndexingDocumentsRepository(session, settings.documents_table)
    queue = EmbeddingQueueRepository(session, settings.embedding_queue_url)

    def unit_of_work() -> IndexingCoordinatorUnitOfWork:
        return IndexingCoordinatorUnitOfWork(documents, queue)

    coordinator = IndexingCoordinatorService(
        processed,
        documents,
        unit_of_work,
        embedding_model=settings.embedding_model,
    )
    return Application(coordinator=coordinator)
