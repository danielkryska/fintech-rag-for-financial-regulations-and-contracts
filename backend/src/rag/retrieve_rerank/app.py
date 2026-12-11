from __future__ import annotations

from dataclasses import dataclass

from rag.commons.auth import AuthService, Claims
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.embedding_worker.repositories.model_adapter import ModelAdapter, build_model_adapter
from rag.retrieve_rerank.business.service import RetrievalService
from rag.retrieve_rerank.repositories.audit import RetrievalAuditRepository
from rag.retrieve_rerank.repositories.llm import QueryRewriter, build_query_rewriter
from rag.retrieve_rerank.repositories.queue import ContextQueueRepository
from rag.retrieve_rerank.repositories.rerank import RerankRepository, build_rerank_repository
from rag.retrieve_rerank.repositories.search import ChunkSearchRepository
from rag.retrieve_rerank.uow import RetrieveUnitOfWork


@dataclass(frozen=True, slots=True)
class Application:
    worker: RetrievalService


def build_application(
    settings: Settings,
    *,
    search: ChunkSearchRepository | None = None,
    embedder: ModelAdapter | None = None,
    rerank: RerankRepository | None = None,
    rewrite: QueryRewriter | None = None,
) -> Application:
    if not settings.opensearch_url:
        raise PermanentError(ErrorCode.CONFIGURATION, "the chunks index is not configured")
    if not settings.retrieve_audience or not settings.context_builder_audience:
        raise PermanentError(ErrorCode.CONFIGURATION, "the token audiences are not configured")

    session = AwsSessionFactory(settings)
    auth = AuthService(settings)
    audit = RetrievalAuditRepository(session, settings.audit_bucket)
    queue = ContextQueueRepository(session, settings.context_builder_queue_url)

    async def verify_token(token: str) -> Claims:
        return await auth.verify_async(token, audience=settings.retrieve_audience)

    async def exchange_token(token: str) -> str:
        return await auth.exchange_token(token, audience=settings.context_builder_audience)

    def unit_of_work() -> RetrieveUnitOfWork:
        return RetrieveUnitOfWork(audit, queue)

    worker = RetrievalService(
        search or ChunkSearchRepository(settings),
        embedder or build_model_adapter(settings),
        unit_of_work,
        verify_token,
        exchange_token,
        top_n=settings.retrieve_top_n,
        entity_boost=settings.entity_boost,
        dense_only=settings.retrieval_dense_only,
        rerank=rerank if rerank is not None else build_rerank_repository(settings),
        rewrite=rewrite if rewrite is not None else build_query_rewriter(settings),
        rerank_timeout_ms=settings.rerank_timeout_ms,
        min_top_score=settings.min_top_score,
        min_margin=settings.min_margin,
    )
    return Application(worker=worker)
