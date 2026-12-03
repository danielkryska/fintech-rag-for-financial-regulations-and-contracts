"""The file service unit of work: one unit per request or registration message.

Services add audit entries while they run; the dispatcher or consumer commits.
A retried request can finish a half-completed commit because every metadata write
is conditional and the audit write is create-only.
"""

from __future__ import annotations

from rag.commons.uow import UnitOfWork
from rag.file_service.repositories.audit import AuditRepository


class FileServiceUnitOfWork(UnitOfWork):
    """Writes the collected audit entries through the WORM audit repository."""

    def __init__(self, audit: AuditRepository) -> None:
        super().__init__()
        self._audit = audit

    async def _commit(self) -> None:
        for entry in self.audit_entries:
            await self._audit.write(entry)
