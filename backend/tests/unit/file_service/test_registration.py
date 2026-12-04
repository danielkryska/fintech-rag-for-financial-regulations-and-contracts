from __future__ import annotations

import asyncio
import hashlib
import json

import pytest
from fakes import (
    NOW,
    FakeDocuments,
    FakeFileIndex,
    FakeRaw,
    FixedDateTime,
    RecordingUnitOfWork,
    direct_s3_body,
    make_record,
    object_info,
    registration_body,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import DocumentStatus, ProcessingStep, StepDone
from rag.file_service.business.registration import (
    OBJECT_MISSING,
    REGISTRATION_MISMATCH,
    UNSUPPORTED_FORMAT_V1,
    RegistrationConsumer,
)
from rag.file_service.repositories.queue import ORCHESTRATOR_QUEUE

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
PDF_DIGEST = hashlib.sha256(PDF_BYTES).hexdigest()
NON_PDF_BYTES = b"PK\x03\x04renamed-docx-body"
NON_PDF_DIGEST = hashlib.sha256(NON_PDF_BYTES).hexdigest()


def _message(body: str) -> IncomingMessage:
    return IncomingMessage(message_id="msg-1", receipt_handle="rh-1", body=body)


async def _service_token() -> str:
    return "rag-ingest-token"


def _record(**overrides: object):
    values: dict[str, object] = {
        "size_bytes": len(PDF_BYTES),
        "sha256": PDF_DIGEST,
    }
    values.update(overrides)
    return make_record(**values)


def _raw(  # noqa: PLR0913 - a test fixture builder
    key: str,
    content: bytes = PDF_BYTES,
    *,
    digest: str | None = None,
    size_bytes: int | None = None,
    content_type: str = "application/pdf",
    max_bytes: int = 52_428_800,
) -> FakeRaw:
    return FakeRaw(
        {
            key: object_info(
                size_bytes=len(content) if size_bytes is None else size_bytes,
                content_type=content_type,
                sha256=digest if digest is not None else hashlib.sha256(content).hexdigest(),
            )
        },
        max_bytes=max_bytes,
        contents={key: content},
    )


def _consumer(documents, raw, unit_of_work_factory, index=None):
    return RegistrationConsumer(
        documents,
        raw,
        unit_of_work_factory,
        file_index=index or FakeFileIndex(),
        service_token=_service_token,
        clock=FixedDateTime(NOW),
    )


def _consume(documents, raw, body, index=None) -> RecordingUnitOfWork:
    unit_of_work = RecordingUnitOfWork()
    consumer = _consumer(documents, raw, lambda: unit_of_work, index)
    asyncio.run(consumer.handle_message(_message(body)))
    return unit_of_work


def _step_done(unit_of_work: RecordingUnitOfWork) -> StepDone:
    message = unit_of_work.outgoing_messages[-1]
    assert isinstance(message.body, StepDone)
    return message.body


def test_valid_pdf_registers_and_emits_a_success_step_done() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = _raw(record.object_key)
    index = FakeFileIndex()

    unit_of_work = _consume(documents, raw, registration_body(record.object_key), index)

    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED
    assert documents.registered == ["doc-1"]
    assert index.indexed[0].status == DocumentStatus.REGISTERED
    assert unit_of_work.commits == 1
    assert unit_of_work.audit_entries[0].stage == "registration"

    message = unit_of_work.outgoing_messages[0]
    assert message.queue == ORCHESTRATOR_QUEUE
    assert message.group_id == "doc-1"
    assert message.dedup_id == f"doc-1:v1:REGISTER:sha:{PDF_DIGEST[:16]}"
    assert message.attributes["Authorization"] == "Bearer rag-ingest-token"
    event = _step_done(unit_of_work)
    assert event.step is ProcessingStep.REGISTER
    assert event.outcome == "succeeded"
    assert event.reasonCode is None
    assert event.outputKey is None


def test_direct_s3_notification_is_accepted() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = _raw(record.object_key)

    unit_of_work = _consume(documents, raw, direct_s3_body(record.object_key))

    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED
    assert _step_done(unit_of_work).outcome == "succeeded"


def test_a_docx_renamed_to_pdf_reports_unsupported_format() -> None:
    record = _record(size_bytes=len(NON_PDF_BYTES), sha256=NON_PDF_DIGEST)
    documents = FakeDocuments([record])
    raw = _raw(record.object_key, NON_PDF_BYTES)
    index = FakeFileIndex()

    unit_of_work = _consume(documents, raw, registration_body(record.object_key), index)

    event = _step_done(unit_of_work)
    assert event.step is ProcessingStep.REGISTER
    assert event.outcome == "failed"
    assert event.reasonCode == UNSUPPORTED_FORMAT_V1
    assert unit_of_work.outgoing_messages[0].attributes["Authorization"] == (
        "Bearer rag-ingest-token"
    )
    assert documents.registered == []
    assert documents.quarantined == []
    assert documents.records["doc-1"].status == DocumentStatus.UPLOADING
    assert index.indexed == []


def test_sha256_is_streamed_across_chunk_boundaries() -> None:
    content = b"%PDF-" + bytes(range(256)) * 32
    digest = hashlib.sha256(content).hexdigest()
    record = _record(size_bytes=len(content), sha256=digest)
    documents = FakeDocuments([record])
    raw = _raw(record.object_key, content)

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED
    assert _step_done(unit_of_work).outcome == "succeeded"


def test_streamed_sha256_mismatch_is_a_registration_mismatch() -> None:
    record = _record(sha256="a" * 64)
    documents = FakeDocuments([record])
    raw = _raw(record.object_key, PDF_BYTES, digest="a" * 64)

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == REGISTRATION_MISMATCH
    assert documents.registered == []


def test_missing_object_reports_object_missing() -> None:
    record = _record()
    documents = FakeDocuments([record])

    unit_of_work = _consume(documents, FakeRaw(), registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == OBJECT_MISSING
    assert documents.registered == []
    assert documents.quarantined == []


def test_object_that_disappears_before_streaming_reports_object_missing() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = FakeRaw(
        {record.object_key: object_info(size_bytes=len(PDF_BYTES), sha256=PDF_DIGEST)},
        contents={},
    )

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == OBJECT_MISSING


def test_size_mismatch_reports_a_registration_mismatch() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = _raw(record.object_key, size_bytes=len(PDF_BYTES) + 1)

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == REGISTRATION_MISMATCH


def test_wrong_content_type_reports_a_registration_mismatch() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = _raw(record.object_key, content_type="text/html")

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == REGISTRATION_MISMATCH


def test_missing_sha256_metadata_reports_a_registration_mismatch() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = FakeRaw(
        {record.object_key: object_info(sha256=None)},
        contents={record.object_key: PDF_BYTES},
    )

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == REGISTRATION_MISMATCH


def test_object_larger_than_the_limit_reports_a_registration_mismatch() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = _raw(record.object_key, max_bytes=10)

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert _step_done(unit_of_work).reasonCode == REGISTRATION_MISMATCH


def test_redelivery_after_registration_reemits_the_same_notice() -> None:
    record = _record()
    documents = FakeDocuments([record])
    raw = _raw(record.object_key)
    index = FakeFileIndex()
    body = registration_body(record.object_key)

    first = _consume(documents, raw, body, index)
    second = _consume(documents, raw, body, index)

    assert first.audit_entries[0].stage == "registration"
    assert documents.registered == ["doc-1"]
    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED
    assert len(index.indexed) == 1
    assert second.audit_entries == ()
    assert second.outgoing_messages[0].dedup_id == first.outgoing_messages[0].dedup_id


def test_archived_record_is_not_resurrected() -> None:
    record = _record(archived=True)
    documents = FakeDocuments([record])

    unit_of_work = _consume(documents, FakeRaw(), registration_body(record.object_key))

    assert documents.registered == []
    assert unit_of_work.outgoing_messages == ()
    assert unit_of_work.audit_entries == ()


def test_quarantined_record_is_a_no_op() -> None:
    record = _record(status=DocumentStatus.QUARANTINED)
    documents = FakeDocuments([record])

    unit_of_work = _consume(documents, FakeRaw(), registration_body(record.object_key))

    assert unit_of_work.outgoing_messages == ()


def test_missing_record_is_a_permanent_error_and_rolls_back() -> None:
    documents = FakeDocuments()
    unit_of_work = RecordingUnitOfWork()
    consumer = _consumer(documents, FakeRaw(), lambda: unit_of_work)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(consumer.handle_message(_message(registration_body("raw/acme/x/1/p.pdf"))))

    assert caught.value.code == ErrorCode.NOT_FOUND
    assert unit_of_work.rollbacks == 1


def test_tenant_or_version_mismatch_is_permanent() -> None:
    record = _record()
    documents = FakeDocuments([record])
    consumer = _consumer(documents, FakeRaw(), RecordingUnitOfWork)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            consumer.handle_message(_message(registration_body("raw/other/doc-1/1/policy.pdf")))
        )

    assert caught.value.code == ErrorCode.VALIDATION_FAILED


def test_invalid_key_is_permanent() -> None:
    consumer = _consumer(FakeDocuments(), FakeRaw(), RecordingUnitOfWork)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(consumer.handle_message(_message(registration_body("processed/not-a-key"))))

    assert caught.value.code == ErrorCode.VALIDATION_FAILED


def test_malformed_event_is_a_parse_error() -> None:
    consumer = _consumer(FakeDocuments(), FakeRaw(), RecordingUnitOfWork)
    body = json.dumps({"detail": {"bucket": {"name": "b"}}})

    with pytest.raises(PermanentError) as caught:
        asyncio.run(consumer.handle_message(_message(body)))

    assert caught.value.code == ErrorCode.VALIDATION_FAILED


def test_transient_head_failure_propagates_and_rolls_back() -> None:
    record = _record()
    documents = FakeDocuments([record])

    class FailingRaw(FakeRaw):
        async def head(self, object_key: str):
            raise TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3 down")

    unit_of_work = RecordingUnitOfWork()
    consumer = _consumer(documents, FailingRaw(), lambda: unit_of_work)

    with pytest.raises(TransientError):
        asyncio.run(consumer.handle_message(_message(registration_body(record.object_key))))

    assert unit_of_work.rollbacks == 1
