from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import FileStatus, ProcessingJob, ProcessingStep, StepDone
from rag.orchestrator.models import DocumentInfo, ProcessingRecord
from rag.orchestrator.repositories.documents import ProcessingDocumentsRepository
from rag.orchestrator.repositories.processing import ProcessingRepository
from rag.orchestrator.repositories.quarantine import QuarantineRepository
from rag.orchestrator.repositories.queue import PDF_QUEUE, PII_QUEUE, TEMP_REG_QUEUE
from rag.orchestrator.transitions import (
    DEFAULT_FAILURE_REASON,
    transition_for,
)

Clock = Callable[[], datetime]
UnitOfWorkFactory = Callable[[], UnitOfWork]

_QUEUE_FOR_STEP = {
    ProcessingStep.EXTRACT: PDF_QUEUE,
    ProcessingStep.REDACT: PII_QUEUE,
    ProcessingStep.PROMOTE: TEMP_REG_QUEUE,
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class OrchestratorService:
    def __init__(
        self,
        documents: ProcessingDocumentsRepository,
        processing: ProcessingRepository,
        quarantine: QuarantineRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._processing = processing
        self._quarantine = quarantine
        self._unit_of_work_factory = unit_of_work_factory
        self._clock = clock

    async def handle_message(self, message: IncomingMessage) -> None:
        event = message.parse_body(StepDone)
        unit_of_work = self._unit_of_work_factory()
        try:
            if event.outcome == "failed":
                await self._handle_failure(event, unit_of_work)
            else:
                await self._handle_success(event, message, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _handle_success(
        self,
        event: StepDone,
        message: IncomingMessage,
        unit_of_work: UnitOfWork,
    ) -> None:
        document = await self._load_document(event)
        if document is None:
            return
        if event.step is ProcessingStep.REGISTER:
            await self._start(document, message, unit_of_work)
            return
        record = await self._processing.get(document.doc_id, document.version)
        if record is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the processing record does not exist",
            )
        if record.status is FileStatus.QUARANTINED:
            return
        transition = transition_for(event.step)
        if transition.next_step is None:
            await self._complete(document, record, event.step, unit_of_work)
            return
        await self._advance(document, record, event.step, message, unit_of_work)

    async def _start(
        self,
        document: DocumentInfo,
        message: IncomingMessage,
        unit_of_work: UnitOfWork,
    ) -> None:
        now = self._clock()
        record = ProcessingRecord(
            doc_id=document.doc_id,
            version=document.version,
            tenant=document.tenant,
            status=FileStatus.EXTRACTING,
            current_step=ProcessingStep.EXTRACT,
            completed_steps=(ProcessingStep.REGISTER,),
            attempts=1,
            started_at=now,
            updated_at=now,
        )
        if await self._processing.create(record):
            await self._documents.apply_processing(
                document,
                status=FileStatus.EXTRACTING,
                current_step=ProcessingStep.EXTRACT,
                attempts=1,
                started_at=now,
                at=now,
            )
            unit_of_work.add_audit(_progress_audit(document, "started", now))
            self._enqueue(ProcessingStep.EXTRACT, document, message, unit_of_work, attempt=1)
            return
        existing = await self._processing.get(document.doc_id, document.version)
        if existing is not None and existing.current_step is ProcessingStep.EXTRACT:
            await self._documents.apply_processing(
                document,
                status=existing.status,
                current_step=existing.current_step,
                attempts=existing.attempts,
                started_at=existing.started_at,
                at=existing.updated_at,
            )
            self._enqueue(
                ProcessingStep.EXTRACT,
                document,
                message,
                unit_of_work,
                attempt=existing.attempts,
            )

    async def _advance(
        self,
        document: DocumentInfo,
        record: ProcessingRecord,
        completed: ProcessingStep,
        message: IncomingMessage,
        unit_of_work: UnitOfWork,
    ) -> None:
        transition = transition_for(completed)
        next_step = transition.next_step
        next_status = transition.next_status
        if next_step is None or next_status is None:
            raise PermanentError(ErrorCode.INTERNAL, "the pipeline has no next step")
        if record.current_step is completed:
            now = self._clock()
            advanced = await self._processing.advance(
                record,
                expected_step=completed,
                next_step=next_step,
                next_status=next_status,
                at=now,
            )
            if advanced:
                await self._documents.apply_processing(
                    document,
                    status=next_status,
                    current_step=next_step,
                    attempts=1,
                    started_at=record.started_at,
                    at=now,
                )
                unit_of_work.add_audit(_progress_audit(document, "advanced", now))
                self._enqueue(next_step, document, message, unit_of_work, attempt=1)
                return
        latest = await self._processing.get(document.doc_id, document.version)
        if latest is not None and latest.current_step is next_step:
            await self._documents.apply_processing(
                document,
                status=latest.status,
                current_step=latest.current_step,
                attempts=latest.attempts,
                started_at=latest.started_at,
                at=latest.updated_at,
            )
            self._enqueue(next_step, document, message, unit_of_work, attempt=latest.attempts)

    async def _complete(
        self,
        document: DocumentInfo,
        record: ProcessingRecord,
        completed: ProcessingStep,
        unit_of_work: UnitOfWork,
    ) -> None:
        if record.current_step is not completed:
            if record.status is FileStatus.PROCESSED and record.current_step is None:
                await self._documents.apply_processing(
                    document,
                    status=FileStatus.PROCESSED,
                    current_step=None,
                    attempts=record.attempts,
                    started_at=record.started_at,
                    at=record.updated_at,
                )
            return
        now = self._clock()
        marked = await self._processing.mark_completed(
            record,
            expected_step=completed,
            at=now,
        )
        if not marked:
            return
        await self._documents.apply_processing(
            document,
            status=FileStatus.PROCESSED,
            current_step=None,
            attempts=record.attempts,
            started_at=record.started_at,
            at=now,
        )
        unit_of_work.add_audit(_progress_audit(document, "completed", now))

    async def _handle_failure(
        self,
        event: StepDone,
        unit_of_work: UnitOfWork,
    ) -> None:
        document = await self._load_document(event)
        if document is None:
            return
        reason = event.reasonCode or DEFAULT_FAILURE_REASON
        record = await self._processing.get(document.doc_id, document.version)
        now = self._clock()
        if record is not None and record.status is FileStatus.QUARANTINED:
            await self._quarantine.store(document, reason_code=reason, at=now)
            return
        if record is not None and record.current_step is not event.step:
            return
        await self._quarantine.store(document, reason_code=reason, at=now)
        quarantined = True
        if record is not None:
            quarantined = await self._processing.mark_quarantined(
                record,
                expected_step=event.step,
                reason_code=reason,
                at=now,
            )
        if not quarantined:
            return
        await self._documents.mark_quarantined(document, reason_code=reason, at=now)
        unit_of_work.add_audit(
            AuditEntry(
                tenant=document.tenant,
                stage="quarantine",
                outcome="failed",
                doc_id=document.doc_id,
                doc_version=document.version,
                reason_code=reason,
                counts={"quarantined": 1},
                occurred_at=now,
            )
        )

    async def _load_document(self, event: StepDone) -> DocumentInfo | None:
        document = await self._documents.get(event.docId, event.version)
        if document is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the document record does not exist")
        return None if document.archived else document

    def _enqueue(
        self,
        step: ProcessingStep,
        document: DocumentInfo,
        message: IncomingMessage,
        unit_of_work: UnitOfWork,
        *,
        attempt: int,
    ) -> None:
        unit_of_work.add_message(
            OutgoingMessage(
                queue=_QUEUE_FOR_STEP[step],
                body=self._job(step, document, attempt),
                group_id=document.doc_id,
                dedup_id=_dedup_id(document, step, attempt),
                attributes=message_attributes(message.bearer_token),
            )
        )

    @staticmethod
    def _job(step: ProcessingStep, document: DocumentInfo, attempt: int) -> ProcessingJob:
        return ProcessingJob(
            docId=document.doc_id,
            version=document.version,
            tenant=document.tenant,
            step=step,
            sourceKey=source_key(step, document),
            attempt=attempt,
        )


def source_key(step: ProcessingStep, document: DocumentInfo) -> str:
    if step is ProcessingStep.EXTRACT:
        return document.object_key
    if step is ProcessingStep.REDACT:
        return f"extract/{document.doc_id}/{document.version}/chunks.json"
    if step is ProcessingStep.PROMOTE:
        return f"pii/{document.doc_id}/{document.version}/chunks.json"
    raise PermanentError(ErrorCode.INTERNAL, "the registration step has no job")


def _dedup_id(document: DocumentInfo, step: ProcessingStep, attempt: int) -> str:
    return f"{document.doc_id}:v{document.version}:{step.value}:attempt:{attempt}"


def _progress_audit(document: DocumentInfo, count: str, at: datetime) -> AuditEntry:
    return AuditEntry(
        tenant=document.tenant,
        stage="processing",
        outcome="ok",
        doc_id=document.doc_id,
        doc_version=document.version,
        counts={count: 1},
        occurred_at=at,
    )
