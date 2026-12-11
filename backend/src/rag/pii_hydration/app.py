from __future__ import annotations

from dataclasses import dataclass

from rag.commons.auth import AuthService, Claims
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.pii_hydration.business.pii_hydration import PiiHydrationService
from rag.pii_hydration.repositories.audit import PiiHydrationAuditRepository
from rag.pii_hydration.repositories.pii_block import PiiBlockRepository
from rag.pii_hydration.repositories.queue import QueryPrepQueueRepository
from rag.pii_hydration.uow import PiiHydrationUnitOfWork
from rag.pii_worker.repositories.ner import NerRepository
from rag.pii_worker.repositories.registry import EntityRegistryRepository
from rag.pii_worker.repositories.registry_store import DynamoEntityRegistryRepository


@dataclass(frozen=True, slots=True)
class Application:
    worker: PiiHydrationService


def build_application(
    settings: Settings,
    *,
    registry: EntityRegistryRepository | None = None,
) -> Application:
    if not settings.ner_url:
        raise PermanentError(ErrorCode.CONFIGURATION, "the NER URL is not configured")
    if not settings.pii_key_alias:
        raise PermanentError(ErrorCode.CONFIGURATION, "the PII key alias is not configured")
    if not settings.pii_hydration_audience or not settings.query_prep_audience:
        raise PermanentError(ErrorCode.CONFIGURATION, "the token audiences are not configured")

    session = AwsSessionFactory(settings)
    entity_registry = registry or DynamoEntityRegistryRepository(
        session,
        table_name=settings.pii_map_table,
        key_alias=settings.pii_key_alias,
    )
    auth = AuthService(settings)
    audit = PiiHydrationAuditRepository(session, settings.audit_bucket)
    queue = QueryPrepQueueRepository(session, settings.query_prep_queue_url)

    async def verify_token(token: str) -> Claims:
        return await auth.verify_async(token, audience=settings.pii_hydration_audience)

    async def exchange_token(token: str) -> str:
        return await auth.exchange_token(token, audience=settings.query_prep_audience)

    def unit_of_work() -> PiiHydrationUnitOfWork:
        return PiiHydrationUnitOfWork(audit, queue)

    worker = PiiHydrationService(
        NerRepository(settings.ner_url, timeout_seconds=settings.ner_timeout_seconds),
        entity_registry,
        PiiBlockRepository(session, settings.pii_key_alias),
        unit_of_work,
        verify_token,
        exchange_token,
    )
    return Application(worker=worker)
