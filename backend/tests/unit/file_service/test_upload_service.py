"""UploadService: records-admin, PDF/size, ACL subset, UPLOADING record, presign."""

from __future__ import annotations

import asyncio

import pytest
from fakes import (
    NOW,
    SHA,
    FakeDocuments,
    FakeFileIndex,
    FakeRaw,
    FixedDateTime,
    RecordingUnitOfWork,
    make_entitlements,
)

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import DocumentCreateRequest, DocumentStatus
from rag.file_service.business.upload import UploadService


def _request(**overrides):
    values = {
        "filename": "policy-2026-01.pdf",
        "sizeBytes": 100,
        "sha256": SHA,
        "mime": "application/pdf",
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
    }
    values.update(overrides)
    return DocumentCreateRequest.model_validate(values)


def _service(documents=None, raw=None, index=None, *, max_bytes=52_428_800):
    return UploadService(
        documents or FakeDocuments(),
        raw or FakeRaw(),
        file_index=index or FakeFileIndex(),
        upload_ttl_seconds=900,
        max_upload_bytes=max_bytes,
        clock=FixedDateTime(NOW),
        id_factory=lambda: "doc-1",
    )


def test_create_writes_uploading_and_returns_a_presigned_url() -> None:
    documents = FakeDocuments()
    raw = FakeRaw()
    index = FakeFileIndex()
    unit_of_work = RecordingUnitOfWork()

    response = asyncio.run(
        _service(documents, raw, index).create(
            _request(),
            make_entitlements(),
            unit_of_work,
        )
    )

    assert response.docId == "doc-1"
    assert response.version == 1
    assert response.uploadUrl.startswith("https://s3.test/raw/acme/doc-1/1/policy-2026-01.pdf")
    record = documents.put_calls[0]
    assert record.status == DocumentStatus.UPLOADING
    assert record.tenant == "acme"
    assert record.acl_groups == ("/acme/geneva",)
    assert record.uploader_id == "rita"
    assert record.object_key == "raw/acme/doc-1/1/policy-2026-01.pdf"
    assert raw.presign_calls == [
        {
            "object_key": "raw/acme/doc-1/1/policy-2026-01.pdf",
            "sha256": SHA,
            "content_length": 100,
            "ttl_seconds": 900,
        }
    ]
    assert index.indexed[0].doc_id == "doc-1"
    assert index.indexed[0].status == DocumentStatus.UPLOADING
    assert unit_of_work.audit_entries[0].stage == "upload"
    assert unit_of_work.audit_entries[0].doc_id == "doc-1"


def test_create_still_succeeds_when_the_index_write_fails() -> None:
    index = FakeFileIndex(index_error=RuntimeError("open search is down"))

    response = asyncio.run(
        _service(index=index).create(
            _request(),
            make_entitlements(),
            RecordingUnitOfWork(),
        )
    )

    assert response.docId == "doc-1"


def test_create_requires_records_admin() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service().create(
                _request(),
                make_entitlements(roles=frozenset({"user"})),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.FORBIDDEN


def test_create_rejects_an_acl_group_outside_the_callers_groups() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service().create(
                _request(aclGroups=["/acme/zurich"]),
                make_entitlements(),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.FORBIDDEN


def test_create_rejects_an_oversized_object() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service(max_bytes=10).create(
                _request(sizeBytes=100),
                make_entitlements(),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.VALIDATION_FAILED


def test_create_sanitises_a_traversal_filename() -> None:
    documents = FakeDocuments()

    asyncio.run(
        _service(documents).create(
            _request(filename="../../policy.pdf"),
            make_entitlements(),
            RecordingUnitOfWork(),
        )
    )

    assert documents.put_calls[0].filename == "policy.pdf"
    assert documents.put_calls[0].object_key == "raw/acme/doc-1/1/policy.pdf"


def test_create_does_not_add_an_audit_entry_when_presign_fails() -> None:
    class FailingRaw(FakeRaw):
        async def presign_put(self, **kwargs):
            raise RuntimeError("presign failed")

    unit_of_work = RecordingUnitOfWork()
    with pytest.raises(RuntimeError):
        asyncio.run(
            _service(raw=FailingRaw()).create(
                _request(),
                make_entitlements(),
                unit_of_work,
            )
        )

    assert unit_of_work.audit_entries == ()
