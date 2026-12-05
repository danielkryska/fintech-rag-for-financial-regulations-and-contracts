from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.commons.settings import Settings
from rag.pii_worker.business.redaction import PiiRedactionWorker
from rag.pii_worker.business.worker import PASSTHROUGH_STAGE, PiiPassThroughWorker
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.ner import NerRepository
from rag.pii_worker.repositories.queue import OrchestratorQueueRepository
from rag.pii_worker.repositories.registry import EntityRegistryRepository
from rag.pii_worker.repositories.registry_store import DynamoEntityRegistryRepository
from rag.pii_worker.uow import PiiWorkerUnitOfWork

REDACT_STAGE = "redact"

UnitOfWorkFactory = Callable[[], PiiWorkerUnitOfWork]


class MessageWorker(Protocol):
    async def handle_message(self, message: IncomingMessage) -> None: ...


@dataclass(frozen=True, slots=True)
class Application:
    worker: MessageWorker


def build_application(
    settings: Settings,
    *,
    registry: EntityRegistryRepository | None = None,
) -> Application:
    session = AwsSessionFactory(settings)
    store = ArtifactStoreRepository(session, settings.temp_chunks_bucket)
    queue = OrchestratorQueueRepository(session, settings.orchestrator_queue_url)

    def unit_of_work() -> PiiWorkerUnitOfWork:
        return PiiWorkerUnitOfWork(store, queue)

    if settings.pii_stage == PASSTHROUGH_STAGE:
        worker: MessageWorker = PiiPassThroughWorker(
            store,
            unit_of_work,
            stage=settings.pii_stage,
        )
    elif settings.pii_stage == REDACT_STAGE:
        if not settings.ner_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the NER URL is not configured",
            )
        entity_registry = registry or DynamoEntityRegistryRepository(
            session,
            table_name=settings.pii_map_table,
            key_alias=settings.pii_key_alias,
        )
        ner = NerRepository(settings.ner_url, timeout_seconds=settings.ner_timeout_seconds)
        worker = PiiRedactionWorker(store, ner, entity_registry, unit_of_work)
    else:
        raise PermanentError(
            ErrorCode.CONFIGURATION,
            "the PII stage is not supported",
        )
    return Application(worker=worker)
