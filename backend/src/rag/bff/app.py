from __future__ import annotations

from dataclasses import dataclass

from rag.bff.business.chunks import ChunkService
from rag.bff.business.feedback import FeedbackService
from rag.bff.business.intake import QuestionIntakeService
from rag.bff.business.quota import QuotaGate
from rag.bff.repositories.chunks import ChunksRepository
from rag.bff.repositories.feedback import FeedbackRepository
from rag.bff.repositories.questions import QuestionsRepository
from rag.bff.repositories.queue import HydrationQueueRepository
from rag.bff.repositories.quota import QuotaRepository
from rag.bff.uow import BffUnitOfWork
from rag.commons.auth import AuthService
from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.file_service.business.entitlement import EntitlementResolver
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.directory import DirectoryRepository


@dataclass(frozen=True, slots=True)
class Application:
    intake: QuestionIntakeService
    cors_allow_origin: str
    feedback: FeedbackService | None = None
    chunks: ChunkService | None = None


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    questions = QuestionsRepository(
        session,
        settings.questions_table,
        ttl_seconds=settings.question_record_ttl_seconds,
    )
    feedback = FeedbackRepository(session, settings.feedback_table)
    chunk_store = ChunksRepository(session, settings.chunks_table)
    quota = QuotaRepository(
        session,
        settings.quota_table,
        user_capacity=settings.quota_user_capacity,
        user_refill_per_second=settings.quota_user_refill_per_second,
        tenant_capacity=settings.quota_tenant_capacity,
        tenant_refill_per_second=settings.quota_tenant_refill_per_second,
    )
    queue = HydrationQueueRepository(session, settings.pii_hydration_queue_url)
    audit = AuditRepository(session, settings.audit_bucket)
    directory = DirectoryRepository(settings)
    entitlements = EntitlementResolver(
        directory,
        cache=EntitlementCache(ttl_seconds=settings.entitlement_cache_seconds),
    )
    auth = AuthService(settings)

    async def exchange_token(token: str) -> str:
        return await auth.exchange_token(token, audience=settings.pii_hydration_audience)

    def unit_of_work() -> BffUnitOfWork:
        return BffUnitOfWork(questions, audit, queue, feedback)

    intake = QuestionIntakeService(
        entitlements,
        QuotaGate(quota, reserve_tokens=settings.quota_reserve_tokens),
        unit_of_work,
        exchange_token,
        stream_path=settings.question_stream_path,
    )
    feedback_service = FeedbackService(questions, unit_of_work)
    chunk_service = ChunkService(entitlements, chunk_store)
    return Application(
        intake=intake,
        feedback=feedback_service,
        chunks=chunk_service,
        cors_allow_origin=settings.cors_allow_origin,
    )
