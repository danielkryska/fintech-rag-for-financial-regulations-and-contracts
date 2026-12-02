"""DocumentService: tenant/ACL filtering, get, and records-admin updates."""

from __future__ import annotations

import asyncio

import pytest
from fakes import (
    NOW,
    FakeDocuments,
    FakeFileIndex,
    FixedDateTime,
    RecordingUnitOfWork,
    make_entitlements,
    make_record,
)

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import DocumentSearchQuery, DocumentStatus, DocumentUpdateRequest
from rag.file_service.business.documents import DocumentService


def _service(records, index=None):
    return DocumentService(
        FakeDocuments(records),
        index or FakeFileIndex(),
        clock=FixedDateTime(NOW),
    )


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
