from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.file_service.repositories.audit import AuditRepository


class FileServiceUnitOfWork(UnitOfWork):
    def __init__(self, audit: AuditRepository) -> None:
        super().__init__()
        self._audit = audit

    async def _commit(self) -> None:
        for entry in self.audit_entries:
            await self._audit.write(entry)
