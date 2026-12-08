from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.embedding_worker.models import CacheEntry
from rag.embedding_worker.repositories.embedding_cache import EmbeddingCacheRepository
from rag.embedding_worker.repositories.index_writer_queue import IndexWriterQueueRepository


class EmbeddingUnitOfWork(UnitOfWork):
    def __init__(
        self,
        cache: EmbeddingCacheRepository,
        queue: IndexWriterQueueRepository,
    ) -> None:
        super().__init__()
        self._cache = cache
        self._queue = queue
        self._cache_entries: list[CacheEntry] = []

    def stage_cache(self, entry: CacheEntry) -> None:
        self._cache_entries.append(entry)

    async def _commit(self) -> None:
        for entry in self._cache_entries:
            await self._cache.put(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
