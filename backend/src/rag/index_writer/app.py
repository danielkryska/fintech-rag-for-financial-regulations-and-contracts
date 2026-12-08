from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.index_writer.business.writer import IndexWriterService
from rag.index_writer.repositories.chunk_store import ChunkStoreRepository
from rag.index_writer.repositories.chunks import ProcessedChunksRepository
from rag.index_writer.repositories.documents import IndexingDocumentsRepository
from rag.index_writer.repositories.embedding_cache import EmbeddingVectorCacheRepository
from rag.index_writer.repositories.manifest import ManifestRepository
from rag.index_writer.repositories.opensearch import OpenSearchRepository
from rag.index_writer.uow import IndexWriterUnitOfWork

UnitOfWorkFactory = Callable[[], IndexWriterUnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    service: IndexWriterService


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    manifest = ManifestRepository(session, settings.processed_bucket)
    processed = ProcessedChunksRepository(session, settings.processed_bucket)
    cache = EmbeddingVectorCacheRepository(session, settings.chunks_table)
    chunk_store = ChunkStoreRepository(session, settings.chunks_table)
    documents = IndexingDocumentsRepository(session, settings.documents_table)
    opensearch = OpenSearchRepository(settings)

    def unit_of_work() -> IndexWriterUnitOfWork:
        return IndexWriterUnitOfWork(chunk_store, opensearch, documents)

    service = IndexWriterService(manifest, processed, cache, documents, unit_of_work)
    return Application(service=service)
