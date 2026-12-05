from __future__ import annotations

import asyncio
from itertools import product

import pytest
from orchestrator_fakes import (
    NOW,
    FakeDocuments,
    FakeProcessing,
    FakeQuarantine,
    FixedDateTime,
    RecordingUnitOfWork,
    make_document,
    make_record,
    step_done_body,
)

from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import FileStatus, ProcessingStep
from rag.orchestrator.business.orchestration import OrchestratorService
from rag.orchestrator.models import ProcessingRecord
from rag.orchestrator.repositories.queue import PDF_QUEUE, PII_QUEUE, TEMP_REG_QUEUE
from rag.orchestrator.transitions import (
    STEP_ORDER,
    TRANSITIONS,
    StepTransition,
    transition_for,
)

ExpectedRow = tuple[ProcessingStep | None, FileStatus | None, FileStatus | None]

EXPECTED_TABLE: dict[ProcessingStep, ExpectedRow] = {
    ProcessingStep.REGISTER: (ProcessingStep.EXTRACT, FileStatus.EXTRACTING, None),
    ProcessingStep.EXTRACT: (ProcessingStep.REDACT, FileStatus.REDACTING, None),
    ProcessingStep.REDACT: (ProcessingStep.PROMOTE, FileStatus.REDACTING, None),
    ProcessingStep.PROMOTE: (None, None, FileStatus.PROCESSED),
}

EXPECTED_ALLOWED_STATUS_PAIRS: frozenset[tuple[ProcessingStep, FileStatus]] = frozenset(
    {
        (ProcessingStep.REGISTER, FileStatus.EXTRACTING),
        (ProcessingStep.EXTRACT, FileStatus.REDACTING),
        (ProcessingStep.REDACT, FileStatus.REDACTING),
        (ProcessingStep.PROMOTE, FileStatus.PROCESSED),
    }
)

STATUS_FOR_STEP: dict[ProcessingStep, FileStatus] = {
    ProcessingStep.REGISTER: FileStatus.REGISTERED,
    ProcessingStep.EXTRACT: FileStatus.EXTRACTING,
    ProcessingStep.REDACT: FileStatus.REDACTING,
    ProcessingStep.PROMOTE: FileStatus.REDACTING,
}

QUEUE_FOR_STEP: dict[ProcessingStep, str] = {
    ProcessingStep.EXTRACT: PDF_QUEUE,
    ProcessingStep.REDACT: PII_QUEUE,
    ProcessingStep.PROMOTE: TEMP_REG_QUEUE,
}


def test_step_order_is_the_pipeline_order() -> None:
    assert STEP_ORDER == (
        ProcessingStep.REGISTER,
        ProcessingStep.EXTRACT,
        ProcessingStep.REDACT,
        ProcessingStep.PROMOTE,
    )


def test_every_step_has_a_transition() -> None:
    assert set(TRANSITIONS) == set(ProcessingStep)


def test_transition_table_is_exactly_the_expected_table() -> None:
    for step, (next_step, next_status, terminal_status) in EXPECTED_TABLE.items():
        assert transition_for(step) == StepTransition(
            completed=step,
            next_step=next_step,
            next_status=next_status,
            terminal_status=terminal_status,
        )


def _allowed_status_pairs() -> set[tuple[ProcessingStep, FileStatus]]:
    pairs: set[tuple[ProcessingStep, FileStatus]] = set()
    for step, transition in TRANSITIONS.items():
        if transition.next_status is not None:
            pairs.add((step, transition.next_status))
        if transition.terminal_status is not None:
            pairs.add((step, transition.terminal_status))
    return pairs


def test_the_table_allows_exactly_the_pipeline_status_pairs() -> None:
    assert _allowed_status_pairs() == set(EXPECTED_ALLOWED_STATUS_PAIRS)


def test_every_other_step_status_pair_is_disallowed() -> None:
    universe = set(product(ProcessingStep, FileStatus))

    for step, status in universe - EXPECTED_ALLOWED_STATUS_PAIRS:
        transition = transition_for(step)
        assert status not in {transition.next_status, transition.terminal_status}


def test_the_success_path_never_produces_the_pre_pipeline_indexing_or_quarantine_statuses() -> None:
    produced = {status for _, status in EXPECTED_ALLOWED_STATUS_PAIRS}

    assert produced == {FileStatus.EXTRACTING, FileStatus.REDACTING, FileStatus.PROCESSED}
    for status in (
        FileStatus.UPLOADING,
        FileStatus.REGISTERED,
        FileStatus.QUARANTINED,
        FileStatus.INDEXING,
        FileStatus.INDEXED,
    ):
        assert status not in produced


def test_pipeline_progress_is_forward_only() -> None:
    order = {step: index for index, step in enumerate(STEP_ORDER)}

    for step, transition in TRANSITIONS.items():
        if transition.next_step is None:
            assert step is ProcessingStep.PROMOTE
            continue
        assert order[transition.next_step] == order[step] + 1


def _record_at(step: ProcessingStep) -> ProcessingRecord:
    index = STEP_ORDER.index(step)
    return make_record(
        status=STATUS_FOR_STEP[step],
        current_step=step,
        completed_steps=STEP_ORDER[:index],
        attempts=1,
    )


def _service(
    documents: FakeDocuments,
    processing: FakeProcessing,
    quarantine: FakeQuarantine | None = None,
) -> tuple[OrchestratorService, RecordingUnitOfWork]:
    unit = RecordingUnitOfWork()
    service = OrchestratorService(
        documents,
        processing,
        quarantine or FakeQuarantine(),
        lambda: unit,
        clock=FixedDateTime(NOW),
    )
    return service, unit


def _run(
    service: OrchestratorService,
    body: str,
) -> None:
    asyncio.run(
        service.handle_message(
            IncomingMessage(
                message_id="m-1",
                receipt_handle="rh-1",
                body=body,
                attributes={"Authorization": "Bearer ingest-token"},
            )
        )
    )


PROCESSING_STEPS = (ProcessingStep.EXTRACT, ProcessingStep.REDACT, ProcessingStep.PROMOTE)


@pytest.mark.parametrize("event_step", PROCESSING_STEPS, ids=lambda step: step.value)
@pytest.mark.parametrize("current_step", PROCESSING_STEPS, ids=lambda step: step.value)
def test_every_success_pair_is_exactly_advance_redeliver_or_no_op(
    event_step: ProcessingStep,
    current_step: ProcessingStep,
) -> None:
    record = _record_at(current_step)
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, step_done_body(step=event_step.value))

    updated = processing.records["doc-1#1"]
    transition = transition_for(current_step)
    if event_step is current_step:
        if transition.next_step is None:
            assert updated.status is FileStatus.PROCESSED
            assert updated.current_step is None
            assert unit.outgoing_messages == ()
        else:
            assert updated.current_step is transition.next_step
            assert updated.status is transition.next_status
            assert unit.outgoing_messages[0].queue == QUEUE_FOR_STEP[transition.next_step]
        return
    assert updated == record
    if transition_for(event_step).next_step is current_step:
        assert unit.outgoing_messages[0].queue == QUEUE_FOR_STEP[current_step]
    else:
        assert unit.outgoing_messages == ()


@pytest.mark.parametrize("step", STEP_ORDER, ids=lambda step: step.value)
def test_every_step_failure_quarantines_the_version(step: ProcessingStep) -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([] if step is ProcessingStep.REGISTER else [_record_at(step)])
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    body = step_done_body(step=step.value, outcome="failed", reason_code="TEST_REASON")
    _run(service, body)

    assert quarantine.calls[0].reason_code == "TEST_REASON"
    assert documents.quarantines == [("doc-1", "TEST_REASON")]
    if step is not ProcessingStep.REGISTER:
        record = processing.records["doc-1#1"]
        assert record.status is FileStatus.QUARANTINED
        assert record.current_step is None
        assert record.reason_code == "TEST_REASON"
    assert unit.audit_entries[0].stage == "quarantine"


@pytest.mark.parametrize("step", STEP_ORDER, ids=lambda step: step.value)
def test_every_redelivered_failure_is_a_quarantine_no_op(step: ProcessingStep) -> None:
    record = make_record(
        status=FileStatus.QUARANTINED,
        current_step=None,
        reason_code="ORIGINAL_REASON",
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    body = step_done_body(step=step.value, outcome="failed", reason_code="REDELIVERED_REASON")
    _run(service, body)

    assert processing.records["doc-1#1"] == record
    assert documents.quarantines == []
    assert quarantine.calls[0].reason_code == "REDELIVERED_REASON"
    assert unit.outgoing_messages == ()
    assert unit.audit_entries == ()


@pytest.mark.parametrize("step", STEP_ORDER, ids=lambda step: step.value)
def test_every_success_on_a_quarantined_record_is_a_no_op(step: ProcessingStep) -> None:
    record = make_record(
        status=FileStatus.QUARANTINED,
        current_step=None,
        reason_code="ORIGINAL_REASON",
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, step_done_body(step=step.value))

    assert processing.records["doc-1#1"] == record
    assert documents.updates == []
    assert unit.outgoing_messages == ()
    assert unit.audit_entries == ()


def test_registration_starts_extraction_without_an_existing_record() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing()
    service, unit = _service(documents, processing)

    _run(service, step_done_body(step=ProcessingStep.REGISTER.value))

    record = processing.records["doc-1#1"]
    assert record.status is FileStatus.EXTRACTING
    assert record.current_step is ProcessingStep.EXTRACT
    assert record.completed_steps == (ProcessingStep.REGISTER,)
    assert unit.outgoing_messages[0].queue == PDF_QUEUE


def test_redelivered_registration_does_not_create_a_second_record() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing()
    service, unit = _service(documents, processing)
    body = step_done_body(step=ProcessingStep.REGISTER.value)

    _run(service, body)
    _run(service, body)

    assert processing.create_calls == 2
    assert len(processing.created) == 1
    assert len(processing.records) == 1
    assert unit.outgoing_messages[-1].queue == PDF_QUEUE


def test_promotion_is_terminal() -> None:
    transition = transition_for(ProcessingStep.PROMOTE)

    assert transition.next_step is None
    assert transition.next_status is None
    assert transition.terminal_status is FileStatus.PROCESSED
