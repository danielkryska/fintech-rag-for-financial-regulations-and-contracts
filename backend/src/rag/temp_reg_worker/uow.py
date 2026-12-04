from __future__ import annotations

from dataclasses import dataclass

from rag.commons.uow import UnitOfWork
from rag.contracts.dtos import FileProcessedEvent
from rag.temp_reg_worker.repositories.artifacts import ProcessedArtifactRepository
from rag.temp_reg_worker.repositories.audit import PromotionAuditRepository
from rag.temp_reg_worker.repositories.events import ProcessedEventRepository
from rag.temp_reg_worker.repositories.queue import OrchestratorQueueRepository


@dataclass(frozen=True, slots=True)
class Artifact:
    key: str
    body: bytes


class TempRegistrationUnitOfWork(UnitOfWork):
    def __init__(
        self,
        artifacts: ProcessedArtifactRepository,
        queue: OrchestratorQueueRepository,
        events: ProcessedEventRepository,
        audit: PromotionAuditRepository,
    ) -> None:
        super().__init__()
        self._artifacts = artifacts
        self._queue = queue
        self._events = events
        self._audit = audit
        self._staged: list[Artifact] = []
        self._event: FileProcessedEvent | None = None

    def stage_artifact(self, artifact: Artifact) -> None:
        self._staged.append(artifact)

    def stage_event(self, event: FileProcessedEvent) -> None:
        self._event = event

    async def _commit(self) -> None:
        for artifact in self._staged:
            await self._artifacts.put_processed(artifact.key, artifact.body)
        # Publish before the one-shot audit marker: if the bus call fails, no
        # marker exists, so redelivery republishes instead of reporting success.
        if self._event is not None:
            await self._events.publish(self._event)
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
