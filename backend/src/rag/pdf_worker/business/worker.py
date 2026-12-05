from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.contracts.dtos import ProcessingJob, ProcessingStep, StepDone
from rag.pdf_worker.business.chunk_file import build_chunk_file
from rag.pdf_worker.business.chunking import TokenCounter, build_chunks
from rag.pdf_worker.business.extraction import PdfExtractionError, extract_document
from rag.pdf_worker.business.sections import build_sections
from rag.pdf_worker.repositories.extract_store import ExtractStoreRepository
from rag.pdf_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.pdf_worker.repositories.raw_documents import RawDocumentsRepository
from rag.pdf_worker.uow import Artifact, PdfWorkerUnitOfWork

OBJECT_MISSING = "OBJECT_MISSING"
StepOutcome = Literal["succeeded", "failed"]
UnitOfWorkFactory = Callable[[], PdfWorkerUnitOfWork]


class PdfWorker:
    def __init__(
        self,
        raw_documents: RawDocumentsRepository,
        store: ExtractStoreRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        counter: TokenCounter,
    ) -> None:
        self._raw = raw_documents
        self._store = store
        self._unit_of_work_factory = unit_of_work_factory
        self._counter = counter

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(ProcessingJob)
        if job.step is not ProcessingStep.EXTRACT:
            raise PermanentError(ErrorCode.VALIDATION_FAILED, "the job is not an extraction step")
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
        unit_of_work: PdfWorkerUnitOfWork,
    ) -> None:
        output_key = extract_object_key(job.docId, job.version)
        if await self._store.exists(output_key):
            self._emit(job, "succeeded", None, output_key, message, unit_of_work)
            return
        try:
            data = await self._raw.get(job.sourceKey)
        except PermanentError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                self._emit(job, "failed", OBJECT_MISSING, None, message, unit_of_work)
                return
            raise
        try:
            document = extract_document(data)
        except PdfExtractionError as exc:
            self._emit(job, "failed", exc.reason_code, None, message, unit_of_work)
            return
        sections = build_sections(document)
        chunks = build_chunks(job.docId, job.version, sections, self._counter)
        unit_of_work.stage_artifact(
            Artifact(
                key=output_key,
                body=build_chunk_file(job.docId, job.version, job.tenant, chunks),
            )
        )
        self._emit(job, "succeeded", None, output_key, message, unit_of_work)

    @staticmethod
    def _emit(  # noqa: PLR0913, PLR0917 - one explicit call per outcome
        job: ProcessingJob,
        outcome: StepOutcome,
        reason_code: str | None,
        output_key: str | None,
        message: IncomingMessage,
        unit_of_work: PdfWorkerUnitOfWork,
    ) -> None:
        unit_of_work.add_message(
            OutgoingMessage(
                queue=ORCHESTRATOR_QUEUE,
                body=StepDone(
                    docId=job.docId,
                    version=job.version,
                    step=ProcessingStep.EXTRACT,
                    outcome=outcome,
                    reasonCode=reason_code,
                    outputKey=output_key,
                ),
                group_id=job.docId,
                dedup_id=(
                    f"{job.docId}:v{job.version}:{ProcessingStep.EXTRACT.value}"
                    f":attempt:{job.attempt}"
                ),
                attributes=message_attributes(message.bearer_token),
            )
        )


def extract_object_key(doc_id: str, version: int) -> str:
    return f"extract/{doc_id}/{version}/chunks.json"
