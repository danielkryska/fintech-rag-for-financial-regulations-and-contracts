from __future__ import annotations

from dataclasses import dataclass

from rag.contracts.dtos import FileStatus, ProcessingStep

STEP_ORDER: tuple[ProcessingStep, ...] = (
    ProcessingStep.REGISTER,
    ProcessingStep.EXTRACT,
    ProcessingStep.REDACT,
    ProcessingStep.PROMOTE,
)

DEFAULT_FAILURE_REASON = "PROCESSING_FAILED"


@dataclass(frozen=True, slots=True)
class StepTransition:
    completed: ProcessingStep
    next_step: ProcessingStep | None
    next_status: FileStatus | None
    terminal_status: FileStatus | None


TRANSITIONS: dict[ProcessingStep, StepTransition] = {
    ProcessingStep.REGISTER: StepTransition(
        completed=ProcessingStep.REGISTER,
        next_step=ProcessingStep.EXTRACT,
        next_status=FileStatus.EXTRACTING,
        terminal_status=None,
    ),
    ProcessingStep.EXTRACT: StepTransition(
        completed=ProcessingStep.EXTRACT,
        next_step=ProcessingStep.REDACT,
        next_status=FileStatus.REDACTING,
        terminal_status=None,
    ),
    ProcessingStep.REDACT: StepTransition(
        completed=ProcessingStep.REDACT,
        next_step=ProcessingStep.PROMOTE,
        # No PROMOTING status exists; the temp-registration worker sets PROCESSED
        # when the promotion finishes, so the document stays REDACTING until then.
        next_status=FileStatus.REDACTING,
        terminal_status=None,
    ),
    ProcessingStep.PROMOTE: StepTransition(
        completed=ProcessingStep.PROMOTE,
        next_step=None,
        next_status=None,
        terminal_status=FileStatus.PROCESSED,
    ),
}


def transition_for(step: ProcessingStep) -> StepTransition:
    return TRANSITIONS[step]
