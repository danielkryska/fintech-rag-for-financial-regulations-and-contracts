from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from fakes import (
    NOW,
    FakeDocuments,
    FakeProcessing,
    FixedDateTime,
    RecordingUnitOfWork,
    make_entitlements,
    make_processing_record,
    make_record,
)

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingJob, ProcessingStep
from rag.file_service.business.retry import RetryService
from rag.file_service.repositories.queue import PDF_QUEUE, PII_QUEUE, TEMP_REG_QUEUE


async def _service_token() -> str:
    return "rag-ingest-token"


def _quarantined_document(**overrides: Any):
    values: dict[str, Any] = {
        "status": DocumentStatus.QUARANTINED,
        "current_step": None,
        "reason_code": "PDF_ENCRYPTED",
        "attempts": 1,
        "started_at": NOW,
    }
    values.update(overrides)
    return make_record(**values)


def _service(documents: FakeDocuments, processing: FakeProcessing) -> RetryService:
    return RetryService(
        documents,
        processing,
        service_token=_service_token,
        clock=FixedDateTime(NOW),
    )


def _retry(
    service: RetryService,
    *,
    entitlements=None,
    unit_of_work: RecordingUnitOfWork | None = None,
):
    return asyncio.run(
        service.retry(
            "doc-1",
            entitlements or make_entitlements(),
            unit_of_work or RecordingUnitOfWork(),
        )
    )


def test_retry_from_a_failed_non_final_step_enqueues_that_step() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing(
        [make_processing_record(completed_steps=(ProcessingStep.REGISTER,))]
    )
    unit_of_work = RecordingUnitOfWork()

    response = _retry(_service(documents, processing), unit_of_work=unit_of_work)

    assert response.docId == "doc-1"
    assert response.version == 1
    assert response.status is FileStatus.EXTRACTING
    assert response.currentStep is ProcessingStep.EXTRACT
    assert response.attempts == 2
    assert response.updatedAt == "2026-12-02T10:00:00Z"
    assert documents.records["doc-1"].status is DocumentStatus.EXTRACTING
    assert documents.records["doc-1"].current_step is ProcessingStep.EXTRACT
    assert documents.records["doc-1"].reason_code is None
    message = unit_of_work.outgoing_messages[0]
    assert message.queue == PDF_QUEUE
    assert isinstance(message.body, ProcessingJob)
    assert message.body.sourceKey == "raw/acme/doc-1/1/policy.pdf"
    assert message.group_id == "doc-1"
    assert message.dedup_id.startswith("doc-1:v1:EXTRACT:retry:")
    assert message.attributes["Authorization"] == "Bearer rag-ingest-token"
    entry = unit_of_work.audit_entries[0]
    assert entry.stage == "retry"
    assert entry.counts == {"requeued": 1}
    assert entry.reason_code == "PDF_ENCRYPTED"


def test_retry_from_a_failed_redaction_uses_the_extract_artifact() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing(
        [
            make_processing_record(
                completed_steps=(ProcessingStep.REGISTER, ProcessingStep.EXTRACT),
            )
        ]
    )
    unit_of_work = RecordingUnitOfWork()

    response = _retry(_service(documents, processing), unit_of_work=unit_of_work)

    assert response.status is FileStatus.REDACTING
    assert response.currentStep is ProcessingStep.REDACT
    message = unit_of_work.outgoing_messages[0]
    assert message.queue == PII_QUEUE
    assert isinstance(message.body, ProcessingJob)
    assert message.body.sourceKey == "extract/doc-1/1/chunks.json"


def test_retry_from_a_quarantined_final_step_retries_promotion() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing(
        [
            make_processing_record(
                completed_steps=(
                    ProcessingStep.REGISTER,
                    ProcessingStep.EXTRACT,
                    ProcessingStep.REDACT,
                ),
            )
        ]
    )
    unit_of_work = RecordingUnitOfWork()

    response = _retry(_service(documents, processing), unit_of_work=unit_of_work)

    assert response.status is FileStatus.REDACTING
    assert response.currentStep is ProcessingStep.PROMOTE
    message = unit_of_work.outgoing_messages[0]
    assert message.queue == TEMP_REG_QUEUE
    assert isinstance(message.body, ProcessingJob)
    assert message.body.sourceKey == "pii/doc-1/1/chunks.json"
    assert ":PROMOTE:retry:" in message.dedup_id


def test_retry_requires_records_admin() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing([make_processing_record()])

    with pytest.raises(PermanentError) as caught:
        _retry(
            _service(documents, processing),
            entitlements=make_entitlements(roles=frozenset({"user"})),
        )

    assert caught.value.code == ErrorCode.FORBIDDEN
    assert processing.reset_calls == []


@pytest.mark.parametrize(
    "status",
    [FileStatus.PROCESSED, FileStatus.INDEXING, FileStatus.INDEXED],
)
def test_retry_is_rejected_for_a_terminal_or_indexing_document(
    status: FileStatus,
) -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing(
        [
            make_processing_record(
                status=status,
                current_step=None,
                completed_steps=(
                    ProcessingStep.REGISTER,
                    ProcessingStep.EXTRACT,
                    ProcessingStep.REDACT,
                    ProcessingStep.PROMOTE,
                ),
            )
        ]
    )

    with pytest.raises(PermanentError) as caught:
        _retry(_service(documents, processing))

    assert caught.value.code == ErrorCode.CONFLICT


def test_retry_is_rejected_when_the_pipeline_has_not_failed() -> None:
    documents = FakeDocuments([make_record(status=DocumentStatus.REGISTERED)])
    processing = FakeProcessing(
        [
            make_processing_record(
                status=FileStatus.REGISTERED,
                current_step=None,
                completed_steps=(ProcessingStep.REGISTER,),
            )
        ]
    )

    with pytest.raises(PermanentError) as caught:
        _retry(_service(documents, processing))

    assert caught.value.code == ErrorCode.CONFLICT


def test_retry_is_rejected_when_registration_never_completed() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing([make_processing_record(completed_steps=())])

    with pytest.raises(PermanentError) as caught:
        _retry(_service(documents, processing))

    assert caught.value.code == ErrorCode.CONFLICT


def test_retry_is_idempotent_and_does_not_enqueue_twice() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing(
        [make_processing_record(completed_steps=(ProcessingStep.REGISTER,))]
    )
    service = _service(documents, processing)

    first = _retry(service)
    repeat_unit = RecordingUnitOfWork()
    second = _retry(service, unit_of_work=repeat_unit)

    assert second == first
    assert len(processing.reset_calls) == 1
    assert repeat_unit.outgoing_messages == ()
    assert repeat_unit.audit_entries == ()


def test_a_concurrent_reset_returns_the_winner_status_without_enqueuing() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing(
        [make_processing_record(completed_steps=(ProcessingStep.REGISTER,))]
    )
    original_get = processing.get

    async def racing_get(doc_id: str, version: int):
        record = await original_get(doc_id, version)
        if record is not None:
            processing.records[f"{doc_id}#{version}"] = replace(
                record,
                status=FileStatus.EXTRACTING,
                current_step=ProcessingStep.EXTRACT,
                attempts=2,
                reason_code=None,
            )
        return record

    processing.get = racing_get  # type: ignore[method-assign]
    unit_of_work = RecordingUnitOfWork()

    response = _retry(_service(documents, processing), unit_of_work=unit_of_work)

    assert response.status is FileStatus.EXTRACTING
    assert response.currentStep is ProcessingStep.EXTRACT
    assert unit_of_work.outgoing_messages == ()
    assert unit_of_work.audit_entries == ()


def test_retry_without_a_processing_record_is_a_conflict() -> None:
    documents = FakeDocuments([_quarantined_document()])
    processing = FakeProcessing()

    with pytest.raises(PermanentError) as caught:
        _retry(_service(documents, processing))

    assert caught.value.code is ErrorCode.CONFLICT
    assert processing.reset_calls == []


def test_retry_of_another_tenants_document_is_not_found() -> None:
    documents = FakeDocuments([_quarantined_document(tenant="other")])
    processing = FakeProcessing([make_processing_record(tenant="other")])

    with pytest.raises(PermanentError) as caught:
        _retry(_service(documents, processing))

    assert caught.value.code == ErrorCode.NOT_FOUND


def test_retry_of_an_archived_document_is_rejected() -> None:
    documents = FakeDocuments([_quarantined_document(archived=True)])
    processing = FakeProcessing([make_processing_record()])

    with pytest.raises(PermanentError) as caught:
        _retry(_service(documents, processing))

    assert caught.value.code == ErrorCode.CONFLICT
