from __future__ import annotations

import pytest

from rag.contracts.dtos import FileStatus, ProcessingStep
from rag.orchestrator.transitions import STEP_ORDER, TRANSITIONS, transition_for


def test_step_order_is_the_pipeline_order() -> None:
    assert STEP_ORDER == (
        ProcessingStep.REGISTER,
        ProcessingStep.EXTRACT,
        ProcessingStep.REDACT,
        ProcessingStep.PROMOTE,
    )


def test_every_step_has_a_transition() -> None:
    assert set(TRANSITIONS) == set(ProcessingStep)


@pytest.mark.parametrize(
    ("completed", "next_step", "next_status"),
    [
        (ProcessingStep.REGISTER, ProcessingStep.EXTRACT, FileStatus.EXTRACTING),
        (ProcessingStep.EXTRACT, ProcessingStep.REDACT, FileStatus.REDACTING),
        (ProcessingStep.REDACT, ProcessingStep.PROMOTE, FileStatus.REDACTING),
    ],
)
def test_a_completed_step_advances_to_the_next(
    completed: ProcessingStep,
    next_step: ProcessingStep,
    next_status: FileStatus,
) -> None:
    transition = transition_for(completed)

    assert transition.completed is completed
    assert transition.next_step is next_step
    assert transition.next_status is next_status
    assert transition.terminal_status is None


def test_promotion_is_terminal() -> None:
    transition = transition_for(ProcessingStep.PROMOTE)

    assert transition.next_step is None
    assert transition.next_status is None
    assert transition.terminal_status is FileStatus.PROCESSED
