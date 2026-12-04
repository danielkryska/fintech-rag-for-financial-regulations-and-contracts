"""Retry service: reset a quarantined processing record and re-enqueue its step.

The orchestrator quarantines every failed step in ``rag-temp-meta`` and clears
``currentStep``. Retry therefore derives the failed step from ``completedSteps``
(the first step that did not complete), resets the record to that step with a
conditional write, resets the ``rag-documents`` mirror, and enqueues the step's
job with a retry-suffixed deduplication id. A retry that arrives while the step
is already in progress is an idempotent no-op.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.iso_time import to_iso
from rag.commons.messaging import OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import (
    DocumentStatus,
    FileStatus,
    ProcessingJob,
    ProcessingStep,
    RetryResponse,
)
from rag.file_service.models import RECORDS_ADMIN_ROLE, DocumentRecord, ProcessingRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.processing import ProcessingRepository
from rag.file_service.repositories.queue import PDF_QUEUE, PII_QUEUE, TEMP_REG_QUEUE

Clock = Callable[[], datetime]
ServiceTokenProvider = Callable[[], Awaitable[str]]

STEP_ORDER: tuple[ProcessingStep, ...] = (
    ProcessingStep.REGISTER,
    ProcessingStep.EXTRACT,
    ProcessingStep.REDACT,
    ProcessingStep.PROMOTE,
)

_STATUS_FOR_STEP: dict[ProcessingStep, FileStatus] = {
    ProcessingStep.EXTRACT: FileStatus.EXTRACTING,
    ProcessingStep.REDACT: FileStatus.REDACTING,
    # No PROMOTING status exists; the promotion runs while the document is REDACTING.
    ProcessingStep.PROMOTE: FileStatus.REDACTING,
}

_QUEUE_FOR_STEP: dict[ProcessingStep, str] = {
    ProcessingStep.EXTRACT: PDF_QUEUE,
    ProcessingStep.REDACT: PII_QUEUE,
    ProcessingStep.PROMOTE: TEMP_REG_QUEUE,
}

_TERMINAL_STATUSES = frozenset({FileStatus.PROCESSED, FileStatus.INDEXING, FileStatus.INDEXED})
_IN_PROGRESS_STEPS = frozenset(
    {ProcessingStep.EXTRACT, ProcessingStep.REDACT, ProcessingStep.PROMOTE}
)
_IN_PROGRESS_STATUSES = frozenset({FileStatus.EXTRACTING, FileStatus.REDACTING})


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RetryService:
    def __init__(
        self,
        documents: DocumentsRepository,
        processing: ProcessingRepository,
        *,
        service_token: ServiceTokenProvider,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._processing = processing
        self._service_token = service_token
        self._clock = clock

    async def retry(
        self,
        doc_id: str,
        entitlements: Entitlements,
        unit_of_work: UnitOfWork,
    ) -> RetryResponse:
        if not entitlements.has_role(RECORDS_ADMIN_ROLE):
            raise PermanentError(ErrorCode.FORBIDDEN, "records-admin role is required")
        document = await self._load_entitled(doc_id, entitlements)
        if document.archived:
            raise PermanentError(ErrorCode.CONFLICT, "an archived document cannot be retried")

        record = await self._processing.get(document.doc_id, document.version)
        if record is None:
            raise PermanentError(ErrorCode.CONFLICT, "the version has no processing record")
        if record.status is not FileStatus.QUARANTINED:
            return self._not_quarantined(record)

        step = _failed_step(record)
        if step is ProcessingStep.REGISTER:
            raise PermanentError(
                ErrorCode.CONFLICT,
                "the registration step cannot be retried from this endpoint",
            )
        status = _STATUS_FOR_STEP[step]
        now = self._clock()
        attempts = record.attempts + 1
        token = await self._service_token()
        reset = await self._processing.reset_for_retry(
            record,
            step=step,
            status=status,
            attempts=attempts,
            started_at=record.started_at,
            at=now,
        )
        if not reset:
            return await self._resolve_concurrent_reset(document, step, status)

        await self._reset_document(
            document,
            step=step,
            status=status,
            attempts=attempts,
            started_at=record.started_at,
            at=now,
        )
        unit_of_work.add_message(
            OutgoingMessage(
                queue=_QUEUE_FOR_STEP[step],
                body=self._job(step, document, attempts),
                group_id=document.doc_id,
                dedup_id=_retry_dedup_id(document, step, now),
                attributes=message_attributes(token),
            )
        )
        unit_of_work.add_audit(_retry_audit(document, record, entitlements, now))
        return _response(document, step, status, attempts, now)

    def _not_quarantined(self, record: ProcessingRecord) -> RetryResponse:
        if record.status in _TERMINAL_STATUSES:
            raise PermanentError(
                ErrorCode.CONFLICT,
                "a final or indexing document cannot be retried",
            )
        if record.status in _IN_PROGRESS_STATUSES and record.current_step in _IN_PROGRESS_STEPS:
            return _response_from_record(record)
        raise PermanentError(ErrorCode.CONFLICT, "the document is not in a retryable state")

    async def _resolve_concurrent_reset(
        self,
        document: DocumentRecord,
        step: ProcessingStep,
        status: FileStatus,
    ) -> RetryResponse:
        latest = await self._processing.get(document.doc_id, document.version)
        if latest is not None and latest.current_step is step and latest.status is status:
            return _response_from_record(latest)
        raise PermanentError(ErrorCode.CONFLICT, "the retry conflicted with a concurrent change")

    async def _reset_document(  # noqa: PLR0913 - one conditional reset
        self,
        document: DocumentRecord,
        *,
        step: ProcessingStep,
        status: FileStatus,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> None:
        reset = await self._documents.reset_processing(
            document,
            status=DocumentStatus(str(status)),
            current_step=step,
            attempts=attempts,
            started_at=started_at,
            at=at,
        )
        if reset:
            return
        latest = await self._documents.get_latest(document.doc_id)
        if (
            latest is not None
            and latest.current_step is step
            and latest.status is DocumentStatus(str(status))
        ):
            return
        raise PermanentError(ErrorCode.CONFLICT, "the document changed concurrently")

    async def _load_entitled(
        self,
        doc_id: str,
        entitlements: Entitlements,
    ) -> DocumentRecord:
        record = await self._documents.get_latest(doc_id)
        if (
            record is None
            or record.tenant != entitlements.tenant
            or not entitlements.can_access(record.acl_groups)
        ):
            raise PermanentError(ErrorCode.NOT_FOUND, "the document was not found")
        return record

    @staticmethod
    def _job(step: ProcessingStep, document: DocumentRecord, attempt: int) -> ProcessingJob:
        return ProcessingJob(
            docId=document.doc_id,
            version=document.version,
            tenant=document.tenant,
            step=step,
            sourceKey=_source_key(step, document),
            attempt=attempt,
        )


def _failed_step(record: ProcessingRecord) -> ProcessingStep:
    for step in STEP_ORDER:
        if step not in record.completed_steps:
            return step
    raise PermanentError(ErrorCode.CONFLICT, "every processing step already completed")


def _source_key(step: ProcessingStep, document: DocumentRecord) -> str:
    if step is ProcessingStep.EXTRACT:
        return document.object_key
    if step is ProcessingStep.REDACT:
        return f"extract/{document.doc_id}/{document.version}/chunks.json"
    if step is ProcessingStep.PROMOTE:
        return f"pii/{document.doc_id}/{document.version}/chunks.json"
    raise PermanentError(ErrorCode.INTERNAL, "the registration step has no job")


def _retry_dedup_id(document: DocumentRecord, step: ProcessingStep, at: datetime) -> str:
    # A retry inside the 5-minute FIFO deduplication window would collapse onto
    # the original step's id, so the retry carries a timestamp suffix.
    suffix = int(at.timestamp() * 1_000_000)
    return f"{document.doc_id}:v{document.version}:{step.value}:retry:{suffix}"


def _retry_audit(
    document: DocumentRecord,
    record: ProcessingRecord,
    entitlements: Entitlements,
    at: datetime,
) -> AuditEntry:
    return AuditEntry(
        tenant=document.tenant,
        stage="retry",
        outcome="ok",
        doc_id=document.doc_id,
        doc_version=document.version,
        actor_id=entitlements.user_id,
        reason_code=record.reason_code,
        counts={"requeued": 1},
        occurred_at=at,
    )


def _response(
    document: DocumentRecord,
    step: ProcessingStep,
    status: FileStatus,
    attempts: int,
    at: datetime,
) -> RetryResponse:
    return RetryResponse(
        docId=document.doc_id,
        version=document.version,
        status=status,
        currentStep=step,
        attempts=attempts,
        updatedAt=to_iso(at),
    )


def _response_from_record(record: ProcessingRecord) -> RetryResponse:
    return RetryResponse(
        docId=record.doc_id,
        version=record.version,
        status=record.status,
        currentStep=record.current_step,
        attempts=record.attempts,
        updatedAt=to_iso(record.updated_at),
    )
