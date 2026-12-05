from __future__ import annotations

from dataclasses import dataclass

from rag.commons.uow import UnitOfWork
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.audit import PiiAuditRepository
from rag.pii_worker.repositories.queue import OrchestratorQueueRepository


@dataclass(frozen=True, slots=True)
class Artifact:
    key: str
    body: bytes


class PiiWorkerUnitOfWork(UnitOfWork):
    def __init__(
        self,
        store: ArtifactStoreRepository,
        queue: OrchestratorQueueRepository,
        audit: PiiAuditRepository,
    ) -> None:
        super().__init__()
        self._store = store
        self._queue = queue
        self._audit = audit
        self._artifact: Artifact | None = None

    def stage_artifact(self, artifact: Artifact) -> None:
        self._artifact = artifact

    async def _commit(self) -> None:
        if self._artifact is not None:
            await self._store.put(self._artifact.key, self._artifact.body)
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
