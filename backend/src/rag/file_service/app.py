"""Application wiring: repositories, services, dispatcher, and consumer.

The Lambda builds one application per warm process. Repositories own every AWS
call; services hold no clients. The wiring reads typed settings only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.commons.uow import UnitOfWork
from rag.file_service.business.archive import ArchiveService
from rag.file_service.business.dispatch import RequestDispatcher
from rag.file_service.business.documents import DocumentService
from rag.file_service.business.entitlement import EntitlementResolver
from rag.file_service.business.registration import RegistrationConsumer
from rag.file_service.business.upload import UploadService
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.audit import AuditRepository
from rag.file_service.repositories.directory import DirectoryRepository
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.raw_documents import RawDocumentsRepository
from rag.file_service.uow import FileServiceUnitOfWork

UnitOfWorkFactory = Callable[[], UnitOfWork]


@dataclass(frozen=True, slots=True)
class Application:
    """The two entry points one warm file-service process serves."""

    dispatcher: RequestDispatcher
    registration: RegistrationConsumer
    cors_allow_origin: str


def build_application(settings: Settings) -> Application:
    """Build the process-wide application from typed settings."""
    session = AwsSessionFactory(settings)
    documents = DocumentsRepository(session, settings.documents_table)
    raw_documents = RawDocumentsRepository(
        session,
        settings.raw_docs_bucket,
        max_upload_bytes=settings.max_upload_bytes,
    )
    file_index = FileIndexRepository(settings)
    audit = AuditRepository(session, settings.audit_bucket)
    directory = DirectoryRepository(settings)
    entitlements = EntitlementResolver(
        directory,
        cache=EntitlementCache(ttl_seconds=settings.entitlement_cache_seconds),
    )

    def unit_of_work() -> UnitOfWork:
        return FileServiceUnitOfWork(audit)

    dispatcher = RequestDispatcher(
        uploads=UploadService(
            documents,
            raw_documents,
            file_index=file_index,
            upload_ttl_seconds=settings.upload_url_ttl_seconds,
            max_upload_bytes=settings.max_upload_bytes,
        ),
        documents=DocumentService(documents, file_index),
        archive=ArchiveService(documents, file_index=file_index),
        entitlements=entitlements,
        unit_of_work_factory=unit_of_work,
    )
    registration = RegistrationConsumer(
        documents,
        raw_documents,
        unit_of_work,
        file_index=file_index,
    )
    return Application(
        dispatcher=dispatcher,
        registration=registration,
        cors_allow_origin=settings.cors_allow_origin,
    )
