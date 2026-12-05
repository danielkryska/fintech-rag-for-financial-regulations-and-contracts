from __future__ import annotations

from typing import Literal

from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.contracts.dtos import ProcessingJob, ProcessingStep, StepDone
from rag.pii_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.pii_worker.uow import PiiWorkerUnitOfWork

StepOutcome = Literal["succeeded", "failed"]


def emit_step_done(  # noqa: PLR0913, PLR0917 - one explicit call per outcome
    job: ProcessingJob,
    outcome: StepOutcome,
    reason_code: str | None,
    output_key: str | None,
    message: IncomingMessage,
    unit_of_work: PiiWorkerUnitOfWork,
    *,
    step: ProcessingStep = ProcessingStep.REDACT,
) -> None:
    unit_of_work.add_message(
        OutgoingMessage(
            queue=ORCHESTRATOR_QUEUE,
            body=StepDone(
                docId=job.docId,
                version=job.version,
                step=step,
                outcome=outcome,
                reasonCode=reason_code,
                outputKey=output_key,
            ),
            group_id=job.docId,
            dedup_id=(f"{job.docId}:v{job.version}:{step.value}:attempt:{job.attempt}"),
            attributes=message_attributes(message.bearer_token),
        )
    )
