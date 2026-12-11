from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.pii_hydration.repositories.audit import PiiHydrationAuditRepository
from rag.pii_hydration.repositories.queue import QueryPrepQueueRepository


class PiiHydrationUnitOfWork(UnitOfWork):
    def __init__(
        self,
        audit: PiiHydrationAuditRepository,
        queue: QueryPrepQueueRepository,
    ) -> None:
        super().__init__()
        self._audit = audit
        self._queue = queue

    async def _commit(self) -> None:
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
