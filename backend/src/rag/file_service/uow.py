from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.queue import OrchestratorQueueRepository


class FileServiceUnitOfWork(UnitOfWork):
    def __init__(
        self,
        audit: AuditRepository,
        queue: OrchestratorQueueRepository | None = None,
    ) -> None:
        super().__init__()
        self._audit = audit
        self._queue = queue

    async def _commit(self) -> None:
        if self._queue is not None:
            for message in self.outgoing_messages:
                await self._queue.send(message)
        for entry in self.audit_entries:
            await self._audit.write(entry)
