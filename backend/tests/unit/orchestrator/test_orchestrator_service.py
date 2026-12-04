from __future__ import annotations

import asyncio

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

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage, MessageParseError
from rag.contracts.dtos import FileStatus, ProcessingJob, ProcessingStep
from rag.orchestrator.business.orchestration import OrchestratorService
from rag.orchestrator.repositories.queue import PDF_QUEUE, PII_QUEUE, TEMP_REG_QUEUE


def _service(
    documents: FakeDocuments,
    processing: FakeProcessing,
    quarantine: FakeQuarantine | None = None,
    unit_of_work: RecordingUnitOfWork | None = None,
) -> tuple[OrchestratorService, RecordingUnitOfWork]:
    unit = unit_of_work or RecordingUnitOfWork()
    service = OrchestratorService(
        documents,
        processing,
        quarantine or FakeQuarantine(),
        lambda: unit,
        clock=FixedDateTime(NOW),
    )
    return service, unit


def _message(body: str, *, token: str | None = None) -> IncomingMessage:
    attributes = {"Authorization": f"Bearer {token}"} if token else {}
    return IncomingMessage(
        message_id="m-1",
        receipt_handle="rh-1",
        body=body,
        attributes=attributes,
    )


def _run(
    service: OrchestratorService,
    unit: RecordingUnitOfWork,
    body: str,
    *,
    token: str | None = None,
) -> None:
    asyncio.run(service.handle_message(_message(body, token=token)))


def _job(unit: RecordingUnitOfWork, index: int = 0) -> ProcessingJob:
    message = unit.outgoing_messages[index]
    assert isinstance(message.body, ProcessingJob)
    return message.body


def test_registration_success_creates_the_record_and_starts_extraction() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing()
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="REGISTER"))

    record = processing.records["doc-1#1"]
    assert record.current_step is ProcessingStep.EXTRACT
    assert record.status is FileStatus.EXTRACTING
    assert record.completed_steps == (ProcessingStep.REGISTER,)
    assert record.attempts == 1
    assert processing.created == [record]
    assert unit.commits == 1
    assert unit.audit_entries[0].stage == "processing"
    assert unit.audit_entries[0].counts == {"started": 1}

    assert documents.updates[0].status is FileStatus.EXTRACTING
    assert documents.updates[0].current_step is ProcessingStep.EXTRACT

    message = unit.outgoing_messages[0]
    assert message.queue == PDF_QUEUE
    assert message.group_id == "doc-1"
    assert message.dedup_id == "doc-1:v1:EXTRACT:attempt:1"
    job = _job(unit)
    assert job.step is ProcessingStep.EXTRACT
    assert job.attempt == 1
    assert job.sourceKey == "raw/acme/doc-1/1/policy.pdf"


def test_redelivered_registration_keeps_one_record_and_resends_the_same_job() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing()
    first_service, first = _service(documents, processing)
    second_service, second = _service(documents, processing)

    _run(first_service, first, step_done_body(step="REGISTER"))
    _run(second_service, second, step_done_body(step="REGISTER"))

    assert processing.create_calls == 2
    assert len(processing.created) == 1
    assert {update.status for update in documents.updates} == {FileStatus.EXTRACTING}
    assert second.outgoing_messages[0].dedup_id == "doc-1:v1:EXTRACT:attempt:1"
    assert second.audit_entries == ()


def test_extract_success_advances_to_redaction() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([make_record()])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="EXTRACT"))

    record = processing.records["doc-1#1"]
    assert record.current_step is ProcessingStep.REDACT
    assert record.status is FileStatus.REDACTING
    assert record.completed_steps == (ProcessingStep.REGISTER, ProcessingStep.EXTRACT)
    assert documents.updates[0].status is FileStatus.REDACTING

    message = unit.outgoing_messages[0]
    assert message.queue == PII_QUEUE
    assert message.dedup_id == "doc-1:v1:REDACT:attempt:1"
    assert _job(unit).sourceKey == "extract/doc-1/1/chunks.json"


def test_redact_success_advances_to_promotion() -> None:
    record = make_record(
        status=FileStatus.REDACTING,
        current_step=ProcessingStep.REDACT,
        completed_steps=(ProcessingStep.REGISTER, ProcessingStep.EXTRACT),
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="REDACT"))

    updated = processing.records["doc-1#1"]
    assert updated.current_step is ProcessingStep.PROMOTE
    assert updated.status is FileStatus.REDACTING
    assert documents.updates[0].status is FileStatus.REDACTING
    assert documents.updates[0].current_step is ProcessingStep.PROMOTE

    message = unit.outgoing_messages[0]
    assert message.queue == TEMP_REG_QUEUE
    assert message.dedup_id == "doc-1:v1:PROMOTE:attempt:1"
    assert _job(unit).sourceKey == "pii/doc-1/1/chunks.json"


def test_promote_success_completes_the_document() -> None:
    record = make_record(
        status=FileStatus.PROCESSED,
        current_step=ProcessingStep.PROMOTE,
        completed_steps=(
            ProcessingStep.REGISTER,
            ProcessingStep.EXTRACT,
            ProcessingStep.REDACT,
        ),
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="PROMOTE"))

    completed = processing.records["doc-1#1"]
    assert completed.status is FileStatus.PROCESSED
    assert completed.current_step is None
    assert completed.completed_steps[-1] is ProcessingStep.PROMOTE
    assert completed.completed_at == NOW
    assert documents.updates[0].current_step is None
    assert unit.outgoing_messages == ()
    assert unit.audit_entries[0].counts == {"completed": 1}


def test_redelivered_promotion_completion_repairs_the_document_mirror() -> None:
    record = make_record(
        status=FileStatus.PROCESSED,
        current_step=None,
        completed_steps=(
            ProcessingStep.REGISTER,
            ProcessingStep.EXTRACT,
            ProcessingStep.REDACT,
            ProcessingStep.PROMOTE,
        ),
        completed_at=NOW,
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="PROMOTE"))

    assert documents.updates[-1].status is FileStatus.PROCESSED
    assert documents.updates[-1].current_step is None
    assert unit.outgoing_messages == ()
    assert unit.audit_entries == ()


def test_crash_after_advance_redelivers_the_next_job_with_the_same_dedup_id() -> None:
    record = make_record(
        status=FileStatus.REDACTING,
        current_step=ProcessingStep.REDACT,
        completed_steps=(ProcessingStep.REGISTER, ProcessingStep.EXTRACT),
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="EXTRACT"))

    assert processing.records["doc-1#1"] == record
    assert documents.updates[-1].status is FileStatus.REDACTING
    assert documents.updates[-1].current_step is ProcessingStep.REDACT
    assert unit.outgoing_messages[0].dedup_id == "doc-1:v1:REDACT:attempt:1"


def test_redelivered_registration_carries_the_record_attempt() -> None:
    record = make_record(current_step=ProcessingStep.EXTRACT, attempts=3)
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="REGISTER"))

    message = unit.outgoing_messages[0]
    assert message.dedup_id == "doc-1:v1:EXTRACT:attempt:3"
    assert _job(unit).attempt == 3


def test_redelivered_step_that_is_already_past_is_a_no_op() -> None:
    record = make_record(
        status=FileStatus.PROCESSED,
        current_step=ProcessingStep.PROMOTE,
        completed_steps=(
            ProcessingStep.REGISTER,
            ProcessingStep.EXTRACT,
            ProcessingStep.REDACT,
        ),
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="EXTRACT"))

    assert processing.records["doc-1#1"] == record
    assert documents.updates == []
    assert unit.outgoing_messages == ()
    assert unit.audit_entries == ()


def test_failed_step_quarantines_the_version() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([make_record()])
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    body = step_done_body(step="EXTRACT", outcome="failed", reason_code="PDF_ENCRYPTED")
    _run(service, unit, body)

    assert quarantine.calls[0].reason_code == "PDF_ENCRYPTED"
    assert quarantine.calls[0].document.object_key == "raw/acme/doc-1/1/policy.pdf"
    record = processing.records["doc-1#1"]
    assert record.status is FileStatus.QUARANTINED
    assert record.current_step is None
    assert record.reason_code == "PDF_ENCRYPTED"
    assert processing.quarantined == [("doc-1", "PDF_ENCRYPTED")]
    assert documents.quarantines == [("doc-1", "PDF_ENCRYPTED")]
    assert unit.outgoing_messages == ()
    assert unit.audit_entries[0].stage == "quarantine"
    assert unit.audit_entries[0].outcome == "failed"
    assert unit.audit_entries[0].reason_code == "PDF_ENCRYPTED"


def test_failed_registration_without_a_processing_record_still_quarantines() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing()
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    _run(
        service,
        unit,
        step_done_body(step="REGISTER", outcome="failed", reason_code="UNSUPPORTED_FORMAT_V1"),
    )

    assert quarantine.calls[0].reason_code == "UNSUPPORTED_FORMAT_V1"
    assert processing.create_calls == 0
    assert documents.quarantines == [("doc-1", "UNSUPPORTED_FORMAT_V1")]
    assert unit.audit_entries[0].doc_version == 1


def test_failed_outcome_without_a_reason_uses_the_default_code() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([make_record()])
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    _run(service, unit, step_done_body(step="EXTRACT", outcome="failed"))

    assert quarantine.calls[0].reason_code == "PROCESSING_FAILED"


def test_redelivered_quarantine_repairs_the_copy_without_duplicating_state() -> None:
    record = make_record(
        status=FileStatus.QUARANTINED,
        current_step=None,
        reason_code="PDF_ENCRYPTED",
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    body = step_done_body(step="EXTRACT", outcome="failed", reason_code="PDF_ENCRYPTED")
    _run(service, unit, body)

    assert len(quarantine.calls) == 1
    assert documents.quarantines == []
    assert unit.audit_entries == ()


def test_stale_failure_for_an_inactive_step_is_ignored() -> None:
    record = make_record(
        status=FileStatus.PROCESSED,
        current_step=ProcessingStep.PROMOTE,
        completed_steps=(
            ProcessingStep.REGISTER,
            ProcessingStep.EXTRACT,
            ProcessingStep.REDACT,
        ),
    )
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing([record])
    quarantine = FakeQuarantine()
    service, unit = _service(documents, processing, quarantine)

    body = step_done_body(step="EXTRACT", outcome="failed", reason_code="PDF_ENCRYPTED")
    _run(service, unit, body)

    assert quarantine.calls == []
    assert processing.records["doc-1#1"] == record
    assert unit.audit_entries == ()


def test_missing_document_is_a_permanent_error_and_rolls_back() -> None:
    service, unit = _service(FakeDocuments(), FakeProcessing())

    with pytest.raises(PermanentError) as caught:
        _run(service, unit, step_done_body(step="EXTRACT"))

    assert caught.value.code == ErrorCode.NOT_FOUND
    assert unit.rollbacks == 1


def test_a_non_registration_step_without_a_processing_record_is_rejected() -> None:
    service, unit = _service(FakeDocuments([make_document()]), FakeProcessing())

    with pytest.raises(PermanentError) as caught:
        _run(service, unit, step_done_body(step="EXTRACT"))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert unit.rollbacks == 1


def test_archived_document_is_a_no_op() -> None:
    documents = FakeDocuments([make_document(archived=True)])
    processing = FakeProcessing([make_record()])
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="EXTRACT"))

    assert processing.records["doc-1#1"].current_step is ProcessingStep.EXTRACT
    assert unit.outgoing_messages == ()
    assert unit.audit_entries == ()


def test_malformed_message_is_a_permanent_parse_error() -> None:
    service, unit = _service(FakeDocuments(), FakeProcessing())

    with pytest.raises(MessageParseError):
        _run(service, unit, "not-json")

    assert unit.commits == 0


def test_transient_document_failure_propagates_and_rolls_back() -> None:
    documents = FakeDocuments()
    documents.error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "dynamodb down")
    service, unit = _service(documents, FakeProcessing())

    with pytest.raises(TransientError):
        _run(service, unit, step_done_body(step="EXTRACT"))

    assert unit.rollbacks == 1


def test_outgoing_job_forwards_the_inbound_service_token() -> None:
    documents = FakeDocuments([make_document()])
    processing = FakeProcessing()
    service, unit = _service(documents, processing)

    _run(service, unit, step_done_body(step="REGISTER"), token="rag-ingest-token")

    assert unit.outgoing_messages[0].attributes["Authorization"] == "Bearer rag-ingest-token"
