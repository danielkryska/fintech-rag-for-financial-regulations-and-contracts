from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.retrieve_rerank.repositories.audit import RetrievalAuditRepository
from rag.retrieve_rerank.repositories.queue import ContextQueueRepository


class RetrieveUnitOfWork(UnitOfWork):
    def __init__(
        self,
        audit: RetrievalAuditRepository,
        queue: ContextQueueRepository,
    ) -> None:
        super().__init__()
        self._audit = audit
        self._queue = queue

    async def _commit(self) -> None:
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
