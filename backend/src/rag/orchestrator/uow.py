from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.orchestrator.repositories.audit import AuditRepository
from rag.orchestrator.repositories.queue import WorkflowQueueRepository


class OrchestratorUnitOfWork(UnitOfWork):
    def __init__(
        self,
        queue: WorkflowQueueRepository,
        audit: AuditRepository,
    ) -> None:
        super().__init__()
        self._queue = queue
        self._audit = audit

    async def _commit(self) -> None:
        for message in self.outgoing_messages:
            await self._queue.send(message)
        for entry in self.audit_entries:
            await self._audit.write(entry)
