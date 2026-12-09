from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.query_prep.repositories.audit import QueryPrepAuditRepository
from rag.query_prep.repositories.queue import RetrieveQueueRepository


class QueryPrepUnitOfWork(UnitOfWork):
    def __init__(
        self,
        audit: QueryPrepAuditRepository,
        queue: RetrieveQueueRepository,
    ) -> None:
        super().__init__()
        self._audit = audit
        self._queue = queue

    async def _commit(self) -> None:
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
