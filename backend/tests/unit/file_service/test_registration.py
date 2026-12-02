"""RegistrationConsumer: verify the object, UPLOADING -> REGISTERED, quarantine."""

from __future__ import annotations

import asyncio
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
from rag.contracts.dtos import DocumentStatus
from rag.file_service.business.registration import (
    OBJECT_MISSING,
    REGISTRATION_MISMATCH,
    RegistrationConsumer,
)


def _message(body: str) -> IncomingMessage:
    return IncomingMessage(message_id="msg-1", receipt_handle="rh-1", body=body)


def _consumer(documents, raw, unit_of_work_factory, index=None):
    return RegistrationConsumer(
        documents,
        raw,
        unit_of_work_factory,
        file_index=index or FakeFileIndex(),
        clock=FixedDateTime(NOW),
    )


def _consume(documents, raw, body, index=None):
    unit_of_work = RecordingUnitOfWork()
    consumer = _consumer(documents, raw, lambda: unit_of_work, index)
    asyncio.run(consumer.handle_message(_message(body)))
    return unit_of_work


def test_valid_object_moves_uploading_to_registered() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info()})
    index = FakeFileIndex()

    unit_of_work = _consume(documents, raw, registration_body(record.object_key), index)

    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED
    assert documents.registered == ["doc-1"]
    assert index.indexed[0].status == DocumentStatus.REGISTERED
    assert unit_of_work.commits == 1
    assert unit_of_work.audit_entries[0].stage == "registration"


def test_direct_s3_notification_is_accepted() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info()})

    _consume(documents, raw, direct_s3_body(record.object_key))

    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED


def test_missing_object_quarantines_the_record() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    index = FakeFileIndex()

    unit_of_work = _consume(
        documents,
        FakeRaw(),
        registration_body(record.object_key),
        index,
    )

    assert documents.quarantined == [("doc-1", OBJECT_MISSING)]
    assert documents.records["doc-1"].status == DocumentStatus.QUARANTINED
    assert index.indexed[0].status == DocumentStatus.QUARANTINED
    assert unit_of_work.audit_entries[0].outcome == "failed"


def test_size_mismatch_quarantines_the_record() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info(size_bytes=99)})

    _consume(documents, raw, registration_body(record.object_key))

    assert documents.quarantined == [("doc-1", REGISTRATION_MISMATCH)]


def test_wrong_content_type_quarantines_the_record() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info(content_type="text/html")})

    _consume(documents, raw, registration_body(record.object_key))

    assert documents.quarantined == [("doc-1", REGISTRATION_MISMATCH)]


def test_sha256_mismatch_quarantines_the_record() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info(sha256="b" * 64)})

    _consume(documents, raw, registration_body(record.object_key))

    assert documents.quarantined == [("doc-1", REGISTRATION_MISMATCH)]


def test_missing_sha256_metadata_quarantines_the_record() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info(sha256=None)})

    _consume(documents, raw, registration_body(record.object_key))

    assert documents.quarantined == [("doc-1", REGISTRATION_MISMATCH)]
    assert documents.records["doc-1"].status == DocumentStatus.QUARANTINED


def test_object_larger_than_the_limit_is_quarantined() -> None:
    record = make_record(size_bytes=100)
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info()}, max_bytes=50)

    _consume(documents, raw, registration_body(record.object_key))

    assert documents.quarantined == [("doc-1", REGISTRATION_MISMATCH)]


def test_already_registered_is_an_idempotent_no_op() -> None:
    record = make_record(status=DocumentStatus.REGISTERED)
    documents = FakeDocuments([record])
    raw = FakeRaw()

    unit_of_work = _consume(documents, raw, registration_body(record.object_key))

    assert documents.registered == []
    assert unit_of_work.audit_entries == ()


def test_redelivered_message_after_registration_is_a_no_op() -> None:
    record = make_record()
    documents = FakeDocuments([record])
    raw = FakeRaw({record.object_key: object_info()})
    index = FakeFileIndex()
    body = registration_body(record.object_key)

    first = _consume(documents, raw, body, index)
    second = _consume(documents, raw, body, index)

    assert first.audit_entries[0].stage == "registration"
    assert second.audit_entries == ()
    assert documents.registered == ["doc-1"]
    assert documents.records["doc-1"].status == DocumentStatus.REGISTERED
    assert len(index.indexed) == 1


def test_archived_record_is_not_resurrected() -> None:
    record = make_record(archived=True)
    documents = FakeDocuments([record])

    unit_of_work = _consume(documents, FakeRaw(), registration_body(record.object_key))

    assert documents.registered == []
    assert unit_of_work.audit_entries == ()


def test_missing_record_is_a_permanent_error_and_rolls_back() -> None:
    documents = FakeDocuments()
    unit_of_work = RecordingUnitOfWork()
    consumer = _consumer(documents, FakeRaw(), lambda: unit_of_work)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(consumer.handle_message(_message(registration_body("raw/acme/x/1/p.pdf"))))

    assert caught.value.code == ErrorCode.NOT_FOUND
    assert unit_of_work.rollbacks == 1


def test_tenant_or_version_mismatch_is_permanent() -> None:
    record = make_record()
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
    record = make_record()
    documents = FakeDocuments([record])

    class FailingRaw(FakeRaw):
        async def head(self, object_key: str):
            raise TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3 down")

    unit_of_work = RecordingUnitOfWork()
    consumer = _consumer(documents, FailingRaw(), lambda: unit_of_work)

    with pytest.raises(TransientError):
        asyncio.run(consumer.handle_message(_message(registration_body(record.object_key))))

    assert unit_of_work.rollbacks == 1
