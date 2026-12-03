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
    """Collects one message's audit entries and outgoing messages."""

    def __init__(self) -> None:
        self._audit_entries: list[AuditEntry] = []
        self._outgoing_messages: list[OutgoingMessage] = []
        self._committed = False

    @property
    def audit_entries(self) -> tuple[AuditEntry, ...]:
        """Audit entries collected for this message."""
        return tuple(self._audit_entries)

    @property
    def outgoing_messages(self) -> tuple[OutgoingMessage, ...]:
        """Messages to publish when the unit commits."""
        return tuple(self._outgoing_messages)

    @property
    def committed(self) -> bool:
        """Whether the unit has already committed successfully."""
        return self._committed

    def add_audit(self, entry: AuditEntry) -> None:
        """Queue one audit entry for the commit."""
        self._audit_entries.append(entry)

    def add_message(self, message: OutgoingMessage) -> None:
        """Queue one outgoing message for the commit."""
        self._outgoing_messages.append(message)

    async def commit(self) -> None:
        """Write the collected state; a second call is a no-op."""
        if self._committed:
            return
        await self._commit()
        self._committed = True

    async def rollback(self) -> None:
        """Discard collected state without writing."""
        self._audit_entries.clear()
        self._outgoing_messages.clear()
        self._committed = False

    @abstractmethod
    async def _commit(self) -> None:
        """Perform the idempotent writes; implemented by each worker's unit of work."""
