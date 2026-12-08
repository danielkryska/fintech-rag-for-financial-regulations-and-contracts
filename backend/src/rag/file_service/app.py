from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.auth import AuthService
from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.commons.uow import UnitOfWork
from rag.file_service.business.archive import ArchiveService
from rag.file_service.business.dispatch import RequestDispatcher
from rag.file_service.business.documents import DocumentService
from rag.file_service.business.entitlement import EntitlementResolver
from rag.file_service.business.registration import INGEST_AUDIENCE, RegistrationConsumer
from rag.file_service.business.retry import RetryService
from rag.file_service.business.upload import UploadService
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.directory import DirectoryRepository
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.events import ProcessedEventRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.processed import ProcessedManifestRepository
from rag.file_service.repositories.processing import ProcessingRepository
from rag.file_service.repositories.queue import (
    ORCHESTRATOR_QUEUE,
    PDF_QUEUE,
    PII_QUEUE,
    TEMP_REG_QUEUE,
    RoutingQueueRepository,
)
from rag.file_service.repositories.raw_documents import RawDocumentsRepository
from rag.file_service.uow import FileServiceUnitOfWork

UnitOfWorkFactory = Callable[[], UnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    dispatcher: RequestDispatcher
    registration: RegistrationConsumer
    cors_allow_origin: str


def build_application(settings: Settings) -> Application:
    session = AwsSessionFactory(settings)
    documents = DocumentsRepository(session, settings.documents_table)
    raw_documents = RawDocumentsRepository(
        session,
        settings.raw_docs_bucket,
        max_upload_bytes=settings.max_upload_bytes,
    )
    file_index = FileIndexRepository(settings)
    audit = AuditRepository(session, settings.audit_bucket)
    processing = ProcessingRepository(
        session,
        settings.temp_meta_table,
        ttl_days=settings.temp_meta_ttl_days,
    )
    queue = RoutingQueueRepository(
        session,
        {
            ORCHESTRATOR_QUEUE: settings.orchestrator_queue_url,
            PDF_QUEUE: settings.pdf_queue_url,
            PII_QUEUE: settings.pii_queue_url,
            TEMP_REG_QUEUE: settings.temp_reg_queue_url,
        },
    )
    processed = ProcessedManifestRepository(session, settings.processed_bucket)
    events = ProcessedEventRepository(session, settings.processed_event_bus)
    directory = DirectoryRepository(settings)
    entitlements = EntitlementResolver(
        directory,
        cache=EntitlementCache(ttl_seconds=settings.entitlement_cache_seconds),
    )
    auth = AuthService(settings)

    async def service_token() -> str:
        return await auth.service_token(audience=INGEST_AUDIENCE)

    def unit_of_work() -> UnitOfWork:
        return FileServiceUnitOfWork(audit, queue)

    dispatcher = RequestDispatcher(
        uploads=UploadService(
            documents,
            raw_documents,
            file_index=file_index,
            upload_ttl_seconds=settings.upload_url_ttl_seconds,
            max_upload_bytes=settings.max_upload_bytes,
        ),
        documents=DocumentService(
            documents,
            file_index,
            processed=processed,
            events=events,
        ),
        archive=ArchiveService(documents, file_index=file_index),
        retries=RetryService(
            documents,
            processing,
            service_token=service_token,
        ),
        entitlements=entitlements,
        unit_of_work_factory=unit_of_work,
    )
    registration = RegistrationConsumer(
        documents,
        raw_documents,
        unit_of_work,
        file_index=file_index,
        service_token=service_token,
    )
    return Application(
        dispatcher=dispatcher,
        registration=registration,
        cors_allow_origin=settings.cors_allow_origin,
    )
