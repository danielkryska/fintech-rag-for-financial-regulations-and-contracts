from __future__ import annotations

import asyncio
import json

import pytest
from orchestrator_fakes import NOW, FakeClient, FakeSession, client_error, make_document

from rag.commons.errors import TransientError
from rag.orchestrator.repositories.quarantine import QuarantineRepository


def _repository(client: FakeClient) -> QuarantineRepository:
    return QuarantineRepository(  # type: ignore[arg-type]
        FakeSession(client),
        raw_bucket="rag-raw-docs",
        quarantine_bucket="rag-quarantine",
    )


def test_store_copies_the_raw_object_and_writes_the_reason() -> None:
    client = FakeClient()

    asyncio.run(
        _repository(client).store(
            make_document(),
            reason_code="PDF_ENCRYPTED",
            at=NOW,
        )
    )

    copy_name, copy_kwargs = client.calls[0]
    assert copy_name == "copy_object"
    assert copy_kwargs["Bucket"] == "rag-quarantine"
    assert copy_kwargs["Key"] == "quarantine/acme/doc-1/1/policy.pdf"
    assert copy_kwargs["CopySource"] == {
        "Bucket": "rag-raw-docs",
        "Key": "raw/acme/doc-1/1/policy.pdf",
    }

    put_name, put_kwargs = client.calls[1]
    assert put_name == "put_object"
    assert put_kwargs["Key"] == "quarantine/acme/doc-1/1/reason.json"
    reason = json.loads(put_kwargs["Body"])
    assert reason == {
        "docId": "doc-1",
        "version": 1,
        "reasonCode": "PDF_ENCRYPTED",
        "quarantinedAt": "2026-12-02T10:00:00Z",
    }


def test_missing_source_still_writes_the_reason() -> None:
    client = FakeClient(copy_error=client_error("NoSuchKey", 404))

    asyncio.run(_repository(client).store(make_document(), reason_code="OBJECT_MISSING", at=NOW))

    assert [name for name, _ in client.calls] == ["copy_object", "put_object"]


def test_transient_copy_error_is_transient_and_writes_no_reason() -> None:
    client = FakeClient(copy_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(
            _repository(client).store(make_document(), reason_code="OBJECT_MISSING", at=NOW)
        )

    assert [name for name, _ in client.calls] == ["copy_object"]


def test_transient_reason_error_is_transient() -> None:
    client = FakeClient(put_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(
            _repository(client).store(make_document(), reason_code="OBJECT_MISSING", at=NOW)
        )
