from __future__ import annotations

import hashlib
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import DocumentStatus, ProcessingStep, StepDone
from rag.file_service.business.indexing import index_best_effort
from rag.file_service.business.presign import parse_object_key
from rag.file_service.events import RegistrationEvent
from rag.file_service.models import (
    CONTENT_TYPE_PDF,
    DocumentRecord,
    RawObjectInfo,
    RegistrationTarget,
)
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.queue import ORCHESTRATOR_QUEUE
from rag.file_service.repositories.raw_documents import RawDocumentsRepository

Clock = Callable[[], datetime]
UnitOfWorkFactory = Callable[[], UnitOfWork]
ServiceTokenProvider = Callable[[], Awaitable[str]]
StepOutcome = Literal["succeeded", "failed"]

OBJECT_MISSING = "OBJECT_MISSING"
REGISTRATION_MISMATCH = "REGISTRATION_MISMATCH"
UNSUPPORTED_FORMAT_V1 = "UNSUPPORTED_FORMAT_V1"
INGEST_AUDIENCE = "rag-ingest"
PDF_MAGIC = b"%PDF-"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RegistrationConsumer:
    def __init__(  # noqa: PLR0913 - the service's explicit dependencies
        self,
        documents: DocumentsRepository,
        raw_documents: RawDocumentsRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        file_index: FileIndexRepository,
        service_token: ServiceTokenProvider,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._raw = raw_documents
        self._unit_of_work_factory = unit_of_work_factory
        self._file_index = file_index
        self._service_token = service_token
        self._clock = clock

    async def handle_message(self, message: IncomingMessage) -> None:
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
            await self._register(target, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _register(
        self,
        target: RegistrationTarget,
        unit_of_work: UnitOfWork,
    ) -> None:
        record = await self._load(target)
        if record is None:
            return
        if record.status == DocumentStatus.REGISTERED:
            await self._emit(record, "succeeded", None, unit_of_work)
            return
        if record.status != DocumentStatus.UPLOADING:
            return
        reason = await self._inspection_failure(record)
        if reason is not None:
            await self._emit(record, "failed", reason, unit_of_work)
            return
        await self._mark_registered(record, unit_of_work)

    async def _load(self, target: RegistrationTarget) -> DocumentRecord | None:
        record = await self._documents.get_latest(target.doc_id)
        if record is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the document record does not exist")
        if record.tenant != target.tenant or record.version != target.version:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the object does not match the document record",
            )
        if record.archived or record.status == DocumentStatus.QUARANTINED:
            return None
        return record

    async def _inspection_failure(self, record: DocumentRecord) -> str | None:
        head = await self._raw.head(record.object_key)
        if head is None:
            return OBJECT_MISSING
        mismatch = _mismatch_reason(record, head, self._raw.max_upload_bytes)
        if mismatch is not None:
            return mismatch
        try:
            digest, is_pdf = await _stream_sha256(self._raw.stream(record.object_key))
        except PermanentError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                return OBJECT_MISSING
            raise
        if not is_pdf:
            return UNSUPPORTED_FORMAT_V1
        if digest != record.sha256:
            return REGISTRATION_MISMATCH
        return None

    async def _mark_registered(
        self,
        record: DocumentRecord,
        unit_of_work: UnitOfWork,
    ) -> None:
        now = self._clock()
        registered = await self._documents.mark_registered(record, registered_at=now)
        if not registered:
            latest = await self._documents.get_latest(record.doc_id)
            if latest is not None and latest.status == DocumentStatus.REGISTERED:
                await self._emit(latest, "succeeded", None, unit_of_work)
            return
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
        await self._emit(record, "succeeded", None, unit_of_work)

    async def _emit(
        self,
        record: DocumentRecord,
        outcome: StepOutcome,
        reason_code: str | None,
        unit_of_work: UnitOfWork,
    ) -> None:
        token = await self._service_token()
        unit_of_work.add_message(
            OutgoingMessage(
                queue=ORCHESTRATOR_QUEUE,
                body=StepDone(
                    docId=record.doc_id,
                    version=record.version,
                    step=ProcessingStep.REGISTER,
                    outcome=outcome,
                    reasonCode=reason_code,
                ),
                group_id=record.doc_id,
                dedup_id=_register_dedup_id(record),
                attributes=message_attributes(token),
            )
        )


def _register_dedup_id(record: DocumentRecord) -> str:
    # Registration has no processing attempt; the declared content hash keeps a
    # redelivered notice stable and distinct from a new upload of the same version.
    token = f"{record.doc_id}:v{record.version}:{ProcessingStep.REGISTER.value}"
    return f"{token}:sha:{record.sha256[:16]}"


async def _stream_sha256(stream: AsyncGenerator[bytes, None]) -> tuple[str, bool]:
    hasher = hashlib.sha256()
    prefix = b""
    try:
        async for chunk in stream:
            if len(prefix) < len(PDF_MAGIC):
                prefix += chunk[: len(PDF_MAGIC) - len(prefix)]
                if not PDF_MAGIC.startswith(prefix):
                    return "", False
            hasher.update(chunk)
    finally:
        await stream.aclose()
    if prefix != PDF_MAGIC:
        return "", False
    return hasher.hexdigest(), True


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
