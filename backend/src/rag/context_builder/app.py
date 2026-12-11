from __future__ import annotations

from dataclasses import dataclass

from rag.commons.auth import AuthService, Claims
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.context_builder.business.service import ContextBuilderService
from rag.context_builder.business.token_budget import TokenCounter
from rag.context_builder.repositories.audit import ContextAuditRepository
from rag.context_builder.repositories.chunks import ContextChunkRepository
from rag.context_builder.repositories.pii_registry import PiiRegistryRepository
from rag.context_builder.repositories.queue import AnswerQueueRepository
from rag.context_builder.tokens import count_tokens
from rag.context_builder.uow import ContextBuilderUnitOfWork


@dataclass(frozen=True, slots=True)
class Application:
    worker: ContextBuilderService


def build_application(
    settings: Settings,
    *,
    chunks: ContextChunkRepository | None = None,
    pii: PiiRegistryRepository | None = None,
    token_counter: TokenCounter | None = None,
) -> Application:
    if not settings.chunks_table:
        raise PermanentError(ErrorCode.CONFIGURATION, "the chunk table is not configured")
    if not settings.pii_map_table or not settings.pii_key_alias:
        raise PermanentError(ErrorCode.CONFIGURATION, "the PII registry is not configured")
    if not settings.context_builder_audience or not settings.answer_audience:
        raise PermanentError(ErrorCode.CONFIGURATION, "the token audiences are not configured")

    session = AwsSessionFactory(settings)
    auth = AuthService(settings)
    audit = ContextAuditRepository(session, settings.audit_bucket)
    queue = AnswerQueueRepository(session, settings.answer_queue_url)

    async def verify_token(token: str) -> Claims:
        return await auth.verify_async(token, audience=settings.context_builder_audience)

    async def exchange_token(token: str) -> str:
        return await auth.exchange_token(token, audience=settings.answer_audience)

    def unit_of_work() -> ContextBuilderUnitOfWork:
        return ContextBuilderUnitOfWork(audit, queue)

    worker = ContextBuilderService(
        chunks or ContextChunkRepository(session, settings.chunks_table),
        pii
        or PiiRegistryRepository(
            session,
            table_name=settings.pii_map_table,
            key_alias=settings.pii_key_alias,
        ),
        unit_of_work,
        verify_token,
        exchange_token,
        token_counter or count_tokens,
        total_budget=settings.prompt_budget_tokens,
        private_tenant=settings.private_tenant,
        min_top_score=settings.min_top_score,
        min_margin=settings.min_margin,
    )
    return Application(worker=worker)
