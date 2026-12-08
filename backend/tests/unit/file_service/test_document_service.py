from __future__ import annotations

import asyncio

import pytest
from fakes import (
    NOW,
    FakeDocuments,
    FakeFileIndex,
    FakeProcessedManifest,
    FixedDateTime,
    RecordingUnitOfWork,
    make_entitlements,
    make_manifest,
    make_record,
)

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import (
    DocumentSearchQuery,
    DocumentStatus,
    DocumentUpdateRequest,
    FileProcessedEvent,
)
from rag.file_service.business.documents import DocumentService
from rag.file_service.repositories.queue import INDEXING_QUEUE

MANIFEST_KEY = "processed/acme/doc-1/v1/manifest.json"


def _service(records, index=None, processed=None):
    return DocumentService(
        FakeDocuments(records),
        index or FakeFileIndex(),
        processed=processed,
        clock=FixedDateTime(NOW),
    )


def _indexed(**overrides):
    values = {"status": DocumentStatus.INDEXED}
    values.update(overrides)
    return make_record(**values)


def _reindex_update(record, request, processed, *, entitlements=None):
    documents = FakeDocuments([record])
    unit_of_work = RecordingUnitOfWork()
    service = DocumentService(
        documents,
        FakeFileIndex(),
        processed=processed,
        clock=FixedDateTime(NOW),
    )
    updated = asyncio.run(
        service.update(
            record.doc_id,
            DocumentUpdateRequest.model_validate(request),
            entitlements or make_entitlements(groups=frozenset({"/acme/geneva", "/acme/zurich"})),
            unit_of_work,
        )
    )
    return documents, unit_of_work, updated


def test_list_filters_by_tenant_and_acl_groups() -> None:
    records = [
        make_record(doc_id="geneva", acl_groups=("/acme/geneva",)),
        make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
        make_record(doc_id="other-tenant", tenant="other"),
    ]

    listing = asyncio.run(
        _service(records).list_visible(
            DocumentSearchQuery(),
            make_entitlements(groups=frozenset({"/acme/geneva"})),
        )
    )

    assert [item.docId for item in listing.items] == ["geneva"]
    assert listing.total == 1


def test_list_excludes_archived_records() -> None:
    records = [make_record(doc_id="active"), make_record(doc_id="old", archived=True)]

    listing = asyncio.run(
        _service(records).list_visible(DocumentSearchQuery(), make_entitlements())
    )

    assert [item.docId for item in listing.items] == ["active"]


def test_list_applies_the_status_filter() -> None:
    records = [
        make_record(doc_id="uploading", status=DocumentStatus.UPLOADING),
        make_record(doc_id="registered", status=DocumentStatus.REGISTERED),
    ]

    listing = asyncio.run(
        _service(records).list_visible(
            DocumentSearchQuery(status=DocumentStatus.REGISTERED),
            make_entitlements(),
        )
    )

    assert [item.docId for item in listing.items] == ["registered"]


def test_name_search_calls_the_index_seam_and_refilters() -> None:
    records = [
        make_record(doc_id="geneva"),
        make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
    ]
    index = FakeFileIndex(("geneva", "zurich"))

    listing = asyncio.run(
        _service(records, index).list_visible(
            DocumentSearchQuery(q="policy"),
            make_entitlements(groups=frozenset({"/acme/geneva"})),
        )
    )

    assert index.calls[0]["filename_query"] == "policy"
    assert index.calls[0]["tenant"] == "acme"
    assert [item.docId for item in listing.items] == ["geneva"]


def test_get_returns_metadata_for_an_entitled_caller() -> None:
    record = make_record()

    document = asyncio.run(_service([record]).get("doc-1", make_entitlements()))

    assert document.docId == "doc-1"
    assert document.archived is False


def test_get_cross_tenant_or_acl_is_not_found() -> None:
    for record in (make_record(tenant="other"), make_record(acl_groups=("/acme/zurich",))):
        with pytest.raises(PermanentError) as caught:
            asyncio.run(_service([record]).get("doc-1", make_entitlements()))
        assert caught.value.code == ErrorCode.NOT_FOUND


def test_get_archived_record_still_returns_it() -> None:
    record = make_record(archived=True)

    document = asyncio.run(_service([record]).get("doc-1", make_entitlements()))

    assert document.archived is True


def test_update_requires_records_admin() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service([make_record()]).update(
                "doc-1",
                DocumentUpdateRequest.model_validate({"filename": "new.pdf"}),
                make_entitlements(roles=frozenset({"user"})),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.FORBIDDEN


def test_update_requires_acl_groups_inside_the_callers_groups() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service([make_record()]).update(
                "doc-1",
                DocumentUpdateRequest.model_validate({"aclGroups": ["/acme/zurich"]}),
                make_entitlements(),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.FORBIDDEN


def test_update_renames_and_updates_metadata() -> None:
    documents = FakeDocuments([make_record()])
    index = FakeFileIndex()
    unit_of_work = RecordingUnitOfWork()
    service = DocumentService(documents, index, clock=FixedDateTime(NOW))

    updated = asyncio.run(
        service.update(
            "doc-1",
            DocumentUpdateRequest.model_validate(
                {
                    "filename": "../renamed.pdf",
                    "docClass": "client",
                    "aclGroups": ["/acme/geneva"],
                }
            ),
            make_entitlements(),
            unit_of_work,
        )
    )

    assert updated.filename == "renamed.pdf"
    assert updated.docClass == "client"
    assert documents.update_calls[0].filename == "renamed.pdf"
    assert index.indexed[0].filename == "renamed.pdf"
    assert unit_of_work.audit_entries[0].stage == "document"


def test_update_conflict_is_reported() -> None:
    documents = FakeDocuments([make_record()])
    documents.conditional_fails = True

    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            DocumentService(documents, FakeFileIndex(), clock=FixedDateTime(NOW)).update(
                "doc-1",
                DocumentUpdateRequest.model_validate({"filename": "new.pdf"}),
                make_entitlements(),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.CONFLICT


def test_an_acl_change_reindexes_an_indexed_document() -> None:
    record = _indexed()
    processed = FakeProcessedManifest({MANIFEST_KEY: make_manifest(chunkCount=3)})

    documents, unit_of_work, updated = _reindex_update(
        record, {"aclGroups": ["/acme/zurich"]}, processed
    )

    assert documents.indexing == ["doc-1"]
    assert updated.aclGroups == ["/acme/zurich"]
    assert updated.status == DocumentStatus.INDEXING
    assert len(unit_of_work.outgoing_messages) == 1
    message = unit_of_work.outgoing_messages[0]
    assert message.queue == INDEXING_QUEUE
    assert isinstance(message.body, FileProcessedEvent)
    assert message.body.docId == "doc-1"
    assert message.body.version == 1
    assert message.body.tenant == "acme"
    assert message.body.manifestKey == MANIFEST_KEY
    assert message.body.chunkCount == 3
    assert message.body.processedAt == "2026-12-02T10:00:00Z"
    assert unit_of_work.audit_entries[0].counts == {"updated": 1, "reindexed": 1}


def test_a_class_change_reindexes_an_indexed_document() -> None:
    documents, unit_of_work, updated = _reindex_update(
        _indexed(),
        {"docClass": "client"},
        FakeProcessedManifest({MANIFEST_KEY: make_manifest()}),
    )

    assert documents.indexing == ["doc-1"]
    assert updated.docClass == "client"
    assert len(unit_of_work.outgoing_messages) == 1


def test_a_filename_only_change_does_not_reindex() -> None:
    documents, unit_of_work, _ = _reindex_update(
        _indexed(),
        {"filename": "renamed.pdf"},
        FakeProcessedManifest({MANIFEST_KEY: make_manifest()}),
    )

    assert documents.indexing == []
    assert unit_of_work.outgoing_messages == ()


def test_the_same_acl_value_does_not_reindex() -> None:
    documents, unit_of_work, _ = _reindex_update(
        _indexed(),
        {"aclGroups": ["/acme/geneva"]},
        FakeProcessedManifest({MANIFEST_KEY: make_manifest()}),
    )

    assert documents.indexing == []
    assert unit_of_work.outgoing_messages == ()


@pytest.mark.parametrize(
    "record",
    [
        make_record(status=DocumentStatus.PROCESSED),
        make_record(status=DocumentStatus.QUARANTINED),
        _indexed(archived=True),
    ],
)
def test_an_unindexed_or_archived_document_is_not_reindexed(record) -> None:
    documents, unit_of_work, _ = _reindex_update(
        record,
        {"aclGroups": ["/acme/zurich"]},
        FakeProcessedManifest({MANIFEST_KEY: make_manifest()}),
    )

    assert documents.indexing == []
    assert unit_of_work.outgoing_messages == ()


def test_a_losing_indexing_guard_does_not_send_the_event() -> None:
    record = _indexed()
    documents = FakeDocuments([record])
    documents.mark_indexing_fails = True
    unit_of_work = RecordingUnitOfWork()

    asyncio.run(
        DocumentService(
            documents,
            FakeFileIndex(),
            processed=FakeProcessedManifest({MANIFEST_KEY: make_manifest()}),
            clock=FixedDateTime(NOW),
        ).update(
            record.doc_id,
            DocumentUpdateRequest.model_validate({"aclGroups": ["/acme/zurich"]}),
            make_entitlements(groups=frozenset({"/acme/geneva", "/acme/zurich"})),
            unit_of_work,
        )
    )

    assert documents.indexing == ["doc-1"]
    assert unit_of_work.outgoing_messages == ()


def test_a_reindex_without_the_processed_store_is_a_configuration_error() -> None:
    with pytest.raises(PermanentError) as caught:
        _reindex_update(_indexed(), {"aclGroups": ["/acme/zurich"]}, None)

    assert caught.value.code == ErrorCode.CONFIGURATION


def test_a_manifest_for_another_version_is_rejected_before_the_write() -> None:
    documents = FakeDocuments([_indexed()])
    processed = FakeProcessedManifest({MANIFEST_KEY: make_manifest(version=2)})

    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            DocumentService(
                documents,
                FakeFileIndex(),
                processed=processed,
                clock=FixedDateTime(NOW),
            ).update(
                "doc-1",
                DocumentUpdateRequest.model_validate({"aclGroups": ["/acme/zurich"]}),
                make_entitlements(groups=frozenset({"/acme/geneva", "/acme/zurich"})),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.VALIDATION_FAILED
    assert documents.update_calls == []
