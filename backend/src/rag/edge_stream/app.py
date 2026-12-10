from __future__ import annotations

from dataclasses import dataclass

from rag.commons.auth import AuthService, Claims
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.edge_stream.business.service import EdgeStreamService
from rag.edge_stream.repositories.audit import StreamAuditRepository
from rag.edge_stream.repositories.questions import QuestionRepository
from rag.edge_stream.repositories.quota import QuotaCheckRepository
from rag.edge_stream.repositories.stream import EdgeStreamRepository


@dataclass(frozen=True, slots=True)
class Application:
    service: EdgeStreamService
    cors_allow_origin: str | None = None


def build_application(
    settings: Settings,
    *,
    questions: QuestionRepository | None = None,
    quota: QuotaCheckRepository | None = None,
    stream: EdgeStreamRepository | None = None,
) -> Application:
    if not settings.valkey_url:
        raise PermanentError(ErrorCode.CONFIGURATION, "the Valkey URL is not configured")
    if not settings.edge_audience:
        raise PermanentError(ErrorCode.CONFIGURATION, "the edge audience is not configured")

    session = AwsSessionFactory(settings)
    auth = AuthService(settings)

    async def verify_token(token: str) -> Claims:
        return await auth.verify_async(token, audience=settings.edge_audience)

    service = EdgeStreamService(
        questions or QuestionRepository(session, settings.questions_table),
        quota
        or QuotaCheckRepository(
            session,
            settings.quota_table,
            user_capacity=settings.quota_user_capacity,
            user_refill_per_second=settings.quota_user_refill_per_second,
            tenant_capacity=settings.quota_tenant_capacity,
            tenant_refill_per_second=settings.quota_tenant_refill_per_second,
        ),
        stream or EdgeStreamRepository(settings.valkey_url),
        StreamAuditRepository(session, settings.audit_bucket),
        verify_token,
        idle_timeout_seconds=settings.edge_idle_timeout_seconds,
        keepalive_seconds=settings.edge_keepalive_seconds,
        block_ms=settings.stream_read_block_ms,
        cancel_ttl_seconds=settings.cancel_ttl_seconds,
    )
    return Application(
        service=service,
        cors_allow_origin=settings.cors_allow_origin.strip() or None,
    )
