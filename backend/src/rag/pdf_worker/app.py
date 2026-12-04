from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.pdf_worker.business.chunking import TiktokenCounter
from rag.pdf_worker.business.worker import PdfWorker
from rag.pdf_worker.repositories.extract_store import ExtractStoreRepository
from rag.pdf_worker.repositories.queue import OrchestratorQueueRepository
from rag.pdf_worker.repositories.raw_documents import RawDocumentsRepository
from rag.pdf_worker.uow import PdfWorkerUnitOfWork

UnitOfWorkFactory = Callable[[], PdfWorkerUnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    worker: PdfWorker


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    raw_documents = RawDocumentsRepository(session, settings.raw_docs_bucket)
    store = ExtractStoreRepository(session, settings.temp_chunks_bucket)
    queue = OrchestratorQueueRepository(session, settings.orchestrator_queue_url)

    def unit_of_work() -> PdfWorkerUnitOfWork:
        return PdfWorkerUnitOfWork(store, queue)

    worker = PdfWorker(
        raw_documents,
        store,
        unit_of_work,
        counter=TiktokenCounter(),
    )
    return Application(worker=worker)
