"""Registration consumer: verify the uploaded raw object and set ``REGISTERED``.

The queue carries the raw-store ``ObjectCreated`` event. The consumer reads the
object facts with ``HeadObject`` and checks them against the metadata record
created at upload time. A mismatch quarantines the record with a machine-readable
reason; a transient dependency failure is retried by SQS.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import DocumentStatus
from rag.file_service.business.indexing import index_best_effort
from rag.file_service.business.presign import parse_object_key
from rag.file_service.events import RegistrationEvent
from rag.file_service.models import CONTENT_TYPE_PDF, DocumentRecord, RawObjectInfo
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.raw_documents import RawDocumentsRepository

Clock = Callable[[], datetime]
UnitOfWorkFactory = Callable[[], UnitOfWork]

TERMINAL_STATUSES: frozenset[DocumentStatus] = frozenset(
    {
        DocumentStatus.REGISTERED,
        DocumentStatus.EXTRACTING,
        DocumentStatus.REDACTING,
        DocumentStatus.PROCESSED,
        DocumentStatus.INDEXING,
        DocumentStatus.INDEXED,
    }
)

OBJECT_MISSING = "OBJECT_MISSING"
REGISTRATION_MISMATCH = "REGISTRATION_MISMATCH"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RegistrationConsumer:
    """Consumes one registration message per unit of work."""

    def __init__(
        self,
        documents: DocumentsRepository,
        raw_documents: RawDocumentsRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        file_index: FileIndexRepository,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._raw = raw_documents
        self._unit_of_work_factory = unit_of_work_factory
        self._file_index = file_index
        self._clock = clock

    async def handle_message(self, message: IncomingMessage) -> None:
        """Parse, verify, and update one message; roll back the unit on failure."""
        event = message.parse_body(RegistrationEvent)
        object_key = event.object_key()
        if not object_key:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the registration event has no object",
            )
        target = parse_object_key(object_key)
        if target is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the registration event key is not a raw-object key",
            )
        unit_of_work = self._unit_of_work_factory()
        try:
            await self._register(target.doc_id, target.tenant, target.version, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _register(
        self,
        doc_id: str,
        tenant: str,
        version: int,
        unit_of_work: UnitOfWork,
    ) -> None:
        record = await self._documents.get_latest(doc_id)
        if record is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the document record does not exist")
        if record.tenant != tenant or record.version != version:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the object does not match the document record",
            )
        if record.archived or record.status == DocumentStatus.QUARANTINED:
            return
        if record.status != DocumentStatus.UPLOADING:
            return

        head = await self._raw.head(record.object_key)
        if head is None:
            await self._quarantine(record, OBJECT_MISSING, unit_of_work)
            return
        reason = _mismatch_reason(record, head, self._raw.max_upload_bytes)
        if reason is not None:
            await self._quarantine(record, reason, unit_of_work)
            return

        now = self._clock()
        registered = await self._documents.mark_registered(record, registered_at=now)
        if not registered:
            latest = await self._documents.get_latest(record.doc_id)
            if latest is not None and latest.status == DocumentStatus.REGISTERED:
                return
            raise PermanentError(ErrorCode.CONFLICT, "the document changed concurrently")
        await index_best_effort(
            self._file_index,
            replace(record, status=DocumentStatus.REGISTERED, updated_at=now),
        )
        unit_of_work.add_audit(
            AuditEntry(
                tenant=record.tenant,
                stage="registration",
                outcome="ok",
                doc_id=record.doc_id,
                counts={"verified": 1},
            )
        )

    async def _quarantine(
        self,
        record: DocumentRecord,
        reason: str,
        unit_of_work: UnitOfWork,
    ) -> None:
        now = self._clock()
        quarantined = await self._documents.mark_quarantined(
            record,
            reason_code=reason,
            quarantined_at=now,
        )
        if not quarantined:
            return
        await index_best_effort(
            self._file_index,
            replace(
                record,
                status=DocumentStatus.QUARANTINED,
                reason_code=reason,
                updated_at=now,
            ),
        )
        unit_of_work.add_audit(
            AuditEntry(
                tenant=record.tenant,
                stage="registration",
                outcome="failed",
                doc_id=record.doc_id,
                reason_code=reason,
                counts={"rejected": 1},
            )
        )


def _mismatch_reason(
    record: DocumentRecord,
    head: RawObjectInfo,
    max_upload_bytes: int,
) -> str | None:
    if head.size_bytes < 1 or head.size_bytes > max_upload_bytes:
        return REGISTRATION_MISMATCH
    if head.size_bytes != record.size_bytes:
        return REGISTRATION_MISMATCH
    if head.content_type.split(";", 1)[0].strip().lower() != CONTENT_TYPE_PDF:
        return REGISTRATION_MISMATCH
    # Fail closed: the upload signs ``x-amz-meta-sha256``, so an object without
    # it cannot be proven to be the bytes the caller declared at upload time.
    if head.sha256 is None or head.sha256.strip().lower() != record.sha256:
        return REGISTRATION_MISMATCH
    return None
