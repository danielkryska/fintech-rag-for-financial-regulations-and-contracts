from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.contracts.dtos import ProcessingJob, ProcessingStep, StepDone
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.pii_worker.uow import Artifact, PiiWorkerUnitOfWork

PASSTHROUGH_STAGE = "passthrough"
PII_STAGE_UNSUPPORTED = "PII_STAGE_UNSUPPORTED"
OBJECT_MISSING = "OBJECT_MISSING"
StepOutcome = Literal["succeeded", "failed"]
UnitOfWorkFactory = Callable[[], PiiWorkerUnitOfWork]


class PiiPassThroughWorker:
    def __init__(
        self,
        store: ArtifactStoreRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        *,
        stage: str,
    ) -> None:
        self._store = store
        self._unit_of_work_factory = unit_of_work_factory
        self._stage = stage

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(ProcessingJob)
        if job.step is not ProcessingStep.REDACT:
            raise PermanentError(ErrorCode.VALIDATION_FAILED, "the job is not a redaction step")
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
        unit_of_work: PiiWorkerUnitOfWork,
    ) -> None:
        output_key = pii_object_key(job.docId, job.version)
        if self._stage != PASSTHROUGH_STAGE:
            self._emit(job, "failed", PII_STAGE_UNSUPPORTED, None, message, unit_of_work)
            return
        if await self._store.exists(output_key):
            self._emit(job, "succeeded", None, output_key, message, unit_of_work)
            return
        try:
            data = await self._store.get(job.sourceKey)
        except PermanentError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                self._emit(job, "failed", OBJECT_MISSING, None, message, unit_of_work)
                return
            raise
        # The pass-through stage is the C2 shim for C3: it copies the extracted
        # artifact byte for byte, so no chunk id, link, page, or section field is
        # recomputed and only the redaction stage may later rewrite text.
        unit_of_work.stage_artifact(Artifact(key=output_key, body=data))
        self._emit(job, "succeeded", None, output_key, message, unit_of_work)

    @staticmethod
    def _emit(  # noqa: PLR0913, PLR0917 - one explicit call per outcome
        job: ProcessingJob,
        outcome: StepOutcome,
        reason_code: str | None,
        output_key: str | None,
        message: IncomingMessage,
        unit_of_work: PiiWorkerUnitOfWork,
    ) -> None:
        unit_of_work.add_message(
            OutgoingMessage(
                queue=ORCHESTRATOR_QUEUE,
                body=StepDone(
                    docId=job.docId,
                    version=job.version,
                    step=ProcessingStep.REDACT,
                    outcome=outcome,
                    reasonCode=reason_code,
                    outputKey=output_key,
                ),
                group_id=job.docId,
                dedup_id=f"{job.docId}:v{job.version}:{ProcessingStep.REDACT.value}",
                attributes=message_attributes(message.bearer_token),
            )
        )


def pii_object_key(doc_id: str, version: int) -> str:
    return f"pii/{doc_id}/{version}/chunks.json"
