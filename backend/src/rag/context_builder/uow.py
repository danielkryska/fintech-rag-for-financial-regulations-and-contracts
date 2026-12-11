from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.context_builder.repositories.audit import ContextAuditRepository
from rag.context_builder.repositories.queue import AnswerQueueRepository


class ContextBuilderUnitOfWork(UnitOfWork):
    def __init__(
        self,
        audit: ContextAuditRepository,
        queue: AnswerQueueRepository,
    ) -> None:
        super().__init__()
        self._audit = audit
        self._queue = queue

    async def _commit(self) -> None:
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
