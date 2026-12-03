"""The unit-of-work base class: one unit per message.

A worker's concrete unit of work collects the audit entries and outgoing
messages in memory while the service runs. ``commit`` writes them; a redelivery
finishes a half commit because every repository write is idempotent. When the
service raises, the route calls ``rollback`` and nothing is written.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from rag.commons.messaging import OutgoingMessage
from rag.commons.uow.audit import AuditEntry


class UnitOfWork(ABC):
    def __init__(self) -> None:
        self._audit_entries: list[AuditEntry] = []
        self._outgoing_messages: list[OutgoingMessage] = []
        self._committed = False

    @property
    def audit_entries(self) -> tuple[AuditEntry, ...]:
        return tuple(self._audit_entries)

    @property
    def outgoing_messages(self) -> tuple[OutgoingMessage, ...]:
        return tuple(self._outgoing_messages)

    @property
    def committed(self) -> bool:
        return self._committed

    def add_audit(self, entry: AuditEntry) -> None:
        self._audit_entries.append(entry)

    def add_message(self, message: OutgoingMessage) -> None:
        self._outgoing_messages.append(message)

    async def commit(self) -> None:
        """Write the collected state; a second call is a no-op."""
        if self._committed:
            return
        await self._commit()
        self._committed = True

    async def rollback(self) -> None:
        self._audit_entries.clear()
        self._outgoing_messages.clear()
        self._committed = False

    @abstractmethod
    async def _commit(self) -> None: ...
