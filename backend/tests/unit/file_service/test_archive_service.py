"""ArchiveService: flag, audit, idempotence, never delete (ADR-0006)."""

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
from rag.contracts.dtos import DocumentArchiveRequest
from rag.file_service.business.archive import ArchiveService


def _service(documents, index=None):
    return ArchiveService(
        documents,
        file_index=index or FakeFileIndex(),
        clock=FixedDateTime(NOW),
    )


def test_archive_sets_the_flag_and_audits_the_move() -> None:
    documents = FakeDocuments([make_record()])
    index = FakeFileIndex()
    unit_of_work = RecordingUnitOfWork()

    archived = asyncio.run(
        _service(documents, index).archive(
            "doc-1",
            DocumentArchiveRequest(reasonCode="SUPERSEDED"),
            make_entitlements(),
            unit_of_work,
        )
    )

    assert archived.archived is True
    assert documents.archived == ["doc-1"]
    assert documents.records["doc-1"].archived is True
    assert documents.records["doc-1"].reason_code is None
    assert index.indexed[0].archived is True
    entry = unit_of_work.audit_entries[0]
    assert entry.stage == "archive"
    assert entry.reason_code == "SUPERSEDED"
    assert entry.counts == {"archived": 1}


def test_archive_is_idempotent_and_does_not_audit_twice() -> None:
    documents = FakeDocuments([make_record(archived=True)])
    unit_of_work = RecordingUnitOfWork()

    archived = asyncio.run(
        _service(documents).archive(
            "doc-1",
            DocumentArchiveRequest(),
            make_entitlements(),
            unit_of_work,
        )
    )

    assert archived.archived is True
    assert documents.archived == []
    assert unit_of_work.audit_entries == ()


def test_archive_requires_records_admin() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service(FakeDocuments([make_record()])).archive(
                "doc-1",
                DocumentArchiveRequest(),
                make_entitlements(roles=frozenset({"user"})),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.FORBIDDEN


def test_archive_cross_tenant_is_not_found() -> None:
    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service(FakeDocuments([make_record(tenant="other")])).archive(
                "doc-1",
                DocumentArchiveRequest(),
                make_entitlements(),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.NOT_FOUND


def test_archive_reports_a_concurrent_change() -> None:
    documents = FakeDocuments([make_record()])
    documents.conditional_fails = True

    with pytest.raises(PermanentError) as caught:
        asyncio.run(
            _service(documents).archive(
                "doc-1",
                DocumentArchiveRequest(),
                make_entitlements(),
                RecordingUnitOfWork(),
            )
        )

    assert caught.value.code == ErrorCode.CONFLICT
