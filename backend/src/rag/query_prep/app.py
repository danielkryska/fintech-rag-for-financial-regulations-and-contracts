from __future__ import annotations

from dataclasses import dataclass

from rag.commons.auth import AuthService, Claims
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings
from rag.query_prep.business.glossary import GlossaryLoader, GlossarySnapshot
from rag.query_prep.business.risk_rules import Classifier, heuristic_classifier
from rag.query_prep.business.service import QueryPreparationService
from rag.query_prep.repositories.audit import QueryPrepAuditRepository
from rag.query_prep.repositories.glossary import GlossaryRepository
from rag.query_prep.repositories.queue import RetrieveQueueRepository
from rag.query_prep.repositories.risk_model import build_risk_classifier
from rag.query_prep.uow import QueryPrepUnitOfWork


@dataclass(frozen=True, slots=True)
class Application:
    worker: QueryPreparationService


def build_application(
    settings: Settings,
    *,
    classifier: Classifier | None = None,
    glossary: GlossaryLoader | None = None,
) -> Application:
    if not settings.query_prep_audience or not settings.retrieve_audience:
        raise PermanentError(ErrorCode.CONFIGURATION, "the token audiences are not configured")

    session = AwsSessionFactory(settings)
    auth = AuthService(settings)
    audit = QueryPrepAuditRepository(session, settings.audit_bucket)
    queue = RetrieveQueueRepository(session, settings.retrieve_queue_url)

    if glossary is None:
        repository = GlossaryRepository(
            session,
            settings.glossary_table,
            version=settings.glossary_version,
            ttl_seconds=settings.glossary_cache_seconds,
        )

        async def load_glossary(acronyms: tuple[str, ...]) -> GlossarySnapshot:
            entries = await repository.get_entries(acronyms)
            return GlossarySnapshot(version=repository.version, entries=entries)

        glossary = load_glossary

    async def verify_token(token: str) -> Claims:
        return await auth.verify_async(token, audience=settings.query_prep_audience)

    async def exchange_token(token: str) -> str:
        return await auth.exchange_token(token, audience=settings.retrieve_audience)

    def unit_of_work() -> QueryPrepUnitOfWork:
        return QueryPrepUnitOfWork(audit, queue)

    worker = QueryPreparationService(
        unit_of_work,
        verify_token,
        exchange_token,
        load_glossary=glossary,
        classifier=classifier or _build_classifier(settings),
        threshold=settings.query_prep_tier_threshold,
    )
    return Application(worker=worker)


def _build_classifier(settings: Settings) -> Classifier:
    if not settings.classifier_model_bucket:
        return heuristic_classifier
    return build_risk_classifier(settings)
