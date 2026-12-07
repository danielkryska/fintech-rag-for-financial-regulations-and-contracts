from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rag.commons.uow import UnitOfWork
from rag.contracts.dtos import DocumentStatus
from rag.indexing_coordinator.models import DocumentInfo
from rag.indexing_coordinator.repositories.documents import IndexingDocumentsRepository
from rag.indexing_coordinator.repositories.embedding_queue import EmbeddingQueueRepository


@dataclass(frozen=True, slots=True)
class StatusUpdate:
    document: DocumentInfo
    target: DocumentStatus
    at: datetime


class IndexingCoordinatorUnitOfWork(UnitOfWork):
    def __init__(
        self,
        documents: IndexingDocumentsRepository,
        queue: EmbeddingQueueRepository,
    ) -> None:
        super().__init__()
        self._documents = documents
        self._queue = queue
        self._status_update: StatusUpdate | None = None

    def stage_indexing(self, document: DocumentInfo, *, at: datetime) -> None:
        self._stage(document, DocumentStatus.INDEXING, at)

    def stage_indexed(self, document: DocumentInfo, *, at: datetime) -> None:
        self._stage(document, DocumentStatus.INDEXED, at)

    def _stage(self, document: DocumentInfo, target: DocumentStatus, at: datetime) -> None:
        if self._status_update is not None:
            raise RuntimeError("only one status update per unit of work")
        self._status_update = StatusUpdate(document, target, at)

    async def _commit(self) -> None:
        if self._status_update is not None and not await self._apply(self._status_update):
            return
        for message in self.outgoing_messages:
            await self._queue.send(message)

    async def _apply(self, update: StatusUpdate) -> bool:
        if update.target is DocumentStatus.INDEXING:
            return await self._documents.mark_indexing(update.document, at=update.at)
        return await self._documents.mark_indexed(update.document, at=update.at)
