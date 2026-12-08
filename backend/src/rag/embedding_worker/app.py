from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.embedding_worker.business.embedder import EmbeddingService
from rag.embedding_worker.repositories.embedding_cache import EmbeddingCacheRepository
from rag.embedding_worker.repositories.index_writer_queue import IndexWriterQueueRepository
from rag.embedding_worker.repositories.model_adapter import build_model_adapter
from rag.embedding_worker.repositories.processed_store import ProcessedChunksRepository
from rag.embedding_worker.uow import EmbeddingUnitOfWork

UnitOfWorkFactory = Callable[[], EmbeddingUnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    service: EmbeddingService


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    processed = ProcessedChunksRepository(session, settings.processed_bucket)
    cache = EmbeddingCacheRepository(session, settings.chunks_table)
    adapter = build_model_adapter(settings)
    queue = IndexWriterQueueRepository(session, settings.index_writer_queue_url)

    def unit_of_work() -> EmbeddingUnitOfWork:
        return EmbeddingUnitOfWork(cache, queue)

    service = EmbeddingService(
        processed,
        cache,
        adapter,
        unit_of_work,
        cost_per_1k_tokens=settings.embedding_cost_per_1k_tokens,
    )
    return Application(service=service)
