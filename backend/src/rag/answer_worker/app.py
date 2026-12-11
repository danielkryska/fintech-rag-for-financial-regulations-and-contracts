from __future__ import annotations

from dataclasses import dataclass

from rag.answer_worker.business.service import AnswerService
from rag.answer_worker.repositories.audit import AnswerAuditRepository
from rag.answer_worker.repositories.llm import (
    ChatClient,
    DeterministicChatClient,
    OpenAIChatClient,
)
from rag.answer_worker.repositories.quota import AnswerUsageRepository
from rag.answer_worker.repositories.stream import AnswerStreamRepository
from rag.answer_worker.repositories.verify import VerifyRepository, build_verify_repository
from rag.answer_worker.uow import AnswerUnitOfWork
from rag.commons.auth import AuthService, Claims
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings


@dataclass(frozen=True, slots=True)
class Application:
    worker: AnswerService


def build_application(
    settings: Settings,
    *,
    llm: ChatClient | None = None,
    stream: AnswerStreamRepository | None = None,
    verifier: VerifyRepository | None = None,
) -> Application:
    if not settings.valkey_url:
        raise PermanentError(ErrorCode.CONFIGURATION, "the Valkey URL is not configured")
    if not settings.answer_audience:
        raise PermanentError(ErrorCode.CONFIGURATION, "the answer audience is not configured")
    if settings.llm_mode == "openai" and not settings.llm_base_url:
        raise PermanentError(ErrorCode.CONFIGURATION, "the LLM base URL is not configured")

    session = AwsSessionFactory(settings)
    auth = AuthService(settings)
    audit = AnswerAuditRepository(session, settings.audit_bucket)
    usage = AnswerUsageRepository(session, settings.quota_table)

    async def verify_token(token: str) -> Claims:
        return await auth.verify_async(token, audience=settings.answer_audience)

    def unit_of_work() -> AnswerUnitOfWork:
        return AnswerUnitOfWork(audit, usage)

    worker = AnswerService(
        llm or _build_llm(settings),
        stream
        or AnswerStreamRepository(
            settings.valkey_url,
            maxlen=settings.answer_stream_maxlen,
            stream_ttl_seconds=settings.answer_stream_ttl_seconds,
        ),
        unit_of_work,
        verify_token,
        prompt_version=settings.answer_prompt_version,
        low_model=settings.llm_low_model,
        verifier=verifier if verifier is not None else build_verify_repository(settings),
    )
    return Application(worker=worker)


def _build_llm(settings: Settings) -> ChatClient:
    if settings.llm_mode == "test_double":
        return DeterministicChatClient(
            model_id=settings.llm_model,
            in_per_1k=settings.llm_cost_in_per_1k,
            out_per_1k=settings.llm_cost_out_per_1k,
        )
    api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key is not None else None
    return OpenAIChatClient(
        base_url=settings.llm_base_url,
        api_key=api_key,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
        in_per_1k=settings.llm_cost_in_per_1k,
        out_per_1k=settings.llm_cost_out_per_1k,
    )
