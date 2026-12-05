from __future__ import annotations

from collections.abc import Callable

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import ProcessingJob, ProcessingStep
from rag.pii_worker.business.completion import emit_step_done
from rag.pii_worker.business.paths import pii_object_key
from rag.pii_worker.business.reasons import OBJECT_MISSING, PII_STAGE_UNSUPPORTED
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.uow import Artifact, PiiWorkerUnitOfWork

PASSTHROUGH_STAGE = "passthrough"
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
            emit_step_done(job, "failed", PII_STAGE_UNSUPPORTED, None, message, unit_of_work)
            return
        if await self._store.exists(output_key):
            emit_step_done(job, "succeeded", None, output_key, message, unit_of_work)
            return
        try:
            data = await self._store.get(job.sourceKey)
        except PermanentError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                emit_step_done(job, "failed", OBJECT_MISSING, None, message, unit_of_work)
                return
            raise
        # Copy byte for byte: a later stage may rewrite only the chunk text.
        unit_of_work.stage_artifact(Artifact(key=output_key, body=data))
        emit_step_done(job, "succeeded", None, output_key, message, unit_of_work)
