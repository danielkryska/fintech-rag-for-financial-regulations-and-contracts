from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.iso_time import to_iso
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import (
    DocumentStatus,
    FileProcessedEvent,
    ProcessingJob,
    ProcessingStep,
    StepDone,
)
from rag.temp_reg_worker.business.manifest import (
    ChunksUnreadable,
    build_manifest,
    manifest_bytes,
    parse_chunk_document,
    processed_chunks_key,
    processed_manifest_key,
)
from rag.temp_reg_worker.models import DocumentInfo
from rag.temp_reg_worker.repositories.artifacts import ProcessedArtifactRepository
from rag.temp_reg_worker.repositories.audit import PromotionAuditRepository
from rag.temp_reg_worker.repositories.documents import ProcessingDocumentsRepository
from rag.temp_reg_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.temp_reg_worker.uow import Artifact, TempRegistrationUnitOfWork

OBJECT_MISSING = "OBJECT_MISSING"
CHUNKS_UNREADABLE_V1 = "CHUNKS_UNREADABLE_V1"
DOCUMENT_METADATA_MISSING = "DOCUMENT_METADATA_MISSING"
StepOutcome = Literal["succeeded", "failed"]
Clock = Callable[[], datetime]
UnitOfWorkFactory = Callable[[], TempRegistrationUnitOfWork]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class TempRegistrationWorker:
    def __init__(
        self,
        documents: ProcessingDocumentsRepository,
        artifacts: ProcessedArtifactRepository,
        audit: PromotionAuditRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._artifacts = artifacts
        self._audit = audit
        self._unit_of_work_factory = unit_of_work_factory
        self._clock = clock

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(ProcessingJob)
        if job.step is not ProcessingStep.PROMOTE:
            raise PermanentError(ErrorCode.VALIDATION_FAILED, "the job is not a promotion step")
        unit_of_work = self._unit_of_work_factory()
        try:
            await self._process(job, message, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _process(
        self,
        job: ProcessingJob,
        message: IncomingMessage,
        unit_of_work: TempRegistrationUnitOfWork,
    ) -> None:
        document = await self._documents.get(job.docId, job.version)
        if document is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the document record does not exist")
        if document.archived or document.status is DocumentStatus.QUARANTINED:
            return
        if document.tenant != job.tenant:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the processing job does not match the document record",
            )
        if not document.acl_groups or not document.doc_class:
            self._emit(job, "failed", DOCUMENT_METADATA_MISSING, None, message, unit_of_work)
            return
        chunks_key = processed_chunks_key(document.tenant, document.doc_id, document.version)
        manifest_key = processed_manifest_key(document.tenant, document.doc_id, document.version)
        if await self._audit.exists(document.tenant, document.doc_id, document.version):
            self._emit(job, "succeeded", None, manifest_key, message, unit_of_work)
            return
        try:
            data = await self._artifacts.get_source(job.sourceKey)
        except PermanentError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                self._emit(job, "failed", OBJECT_MISSING, None, message, unit_of_work)
                return
            raise
        try:
            chunk_document = parse_chunk_document(data)
            manifest = build_manifest(document, chunk_document)
        except ChunksUnreadable:
            self._emit(job, "failed", CHUNKS_UNREADABLE_V1, None, message, unit_of_work)
            return
        now = self._clock()
        if not await self._promote_status(document, now):
            return
        unit_of_work.stage_artifact(Artifact(key=chunks_key, body=data))
        unit_of_work.stage_artifact(Artifact(key=manifest_key, body=manifest_bytes(manifest)))
        unit_of_work.add_audit(
            AuditEntry(
                tenant=document.tenant,
                stage="promotion",
                outcome="ok",
                doc_id=document.doc_id,
                doc_version=document.version,
                counts={"promoted": 1, "chunks": chunk_document.chunk_count},
                occurred_at=now,
            )
        )
        unit_of_work.stage_event(
            FileProcessedEvent(
                docId=document.doc_id,
                version=document.version,
                tenant=document.tenant,
                manifestKey=manifest_key,
                chunkCount=chunk_document.chunk_count,
                processedAt=to_iso(now),
            )
        )
        self._emit(job, "succeeded", None, manifest_key, message, unit_of_work)

    async def _promote_status(self, document: DocumentInfo, at: datetime) -> bool:
        if await self._documents.mark_processed(document, at=at):
            return True
        latest = await self._documents.get(document.doc_id, document.version)
        if latest is None or latest.archived or latest.status is DocumentStatus.QUARANTINED:
            return False
        return True

    @staticmethod
    def _emit(  # noqa: PLR0913, PLR0917 - one explicit call per outcome
        job: ProcessingJob,
        outcome: StepOutcome,
        reason_code: str | None,
        output_key: str | None,
        message: IncomingMessage,
        unit_of_work: TempRegistrationUnitOfWork,
    ) -> None:
        unit_of_work.add_message(
            OutgoingMessage(
                queue=ORCHESTRATOR_QUEUE,
                body=StepDone(
                    docId=job.docId,
                    version=job.version,
                    step=ProcessingStep.PROMOTE,
                    outcome=outcome,
                    reasonCode=reason_code,
                    outputKey=output_key,
                ),
                group_id=job.docId,
                dedup_id=(
                    f"{job.docId}:v{job.version}:{ProcessingStep.PROMOTE.value}"
                    f":attempt:{job.attempt}"
                ),
                attributes=message_attributes(message.bearer_token),
            )
        )
