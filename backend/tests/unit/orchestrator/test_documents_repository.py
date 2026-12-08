from __future__ import annotations

import asyncio
import re

import pytest
from orchestrator_fakes import NOW, FakeClient, FakeSession, client_error, make_document

from rag.commons.errors import TransientError
from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingStep
from rag.orchestrator.repositories.documents import ProcessingDocumentsRepository

TABLE = "rag-documents"


def _assert_every_expression_name_is_defined(kwargs: dict) -> None:
    expressions = f"{kwargs['UpdateExpression']} {kwargs['ConditionExpression']}"
    used = set(re.findall(r"#[A-Za-z0-9_]+", expressions))
    assert used <= set(kwargs["ExpressionAttributeNames"])


def _repository(client: FakeClient) -> ProcessingDocumentsRepository:
    return ProcessingDocumentsRepository(FakeSession(client), TABLE)  # type: ignore[arg-type]


def _item() -> dict:
    return {
        "docId": {"S": "doc-1"},
        "version": {"N": "1"},
        "tenant": {"S": "acme"},
        "filename": {"S": "policy.pdf"},
        "objectKey": {"S": "raw/acme/doc-1/1/policy.pdf"},
        "status": {"S": "REGISTERED"},
        "archived": {"BOOL": False},
    }


def test_get_parses_the_document_record() -> None:
    repository = _repository(FakeClient(get_response={"Item": _item()}))

    document = asyncio.run(repository.get("doc-1", 1))

    assert document is not None
    assert document.tenant == "acme"
    assert document.object_key == "raw/acme/doc-1/1/policy.pdf"
    assert document.status is DocumentStatus.REGISTERED
    assert document.archived is False


def test_get_returns_none_when_the_item_is_absent() -> None:
    repository = _repository(FakeClient(get_response={}))

    assert asyncio.run(repository.get("doc-1", 1)) is None


def test_apply_processing_mirrors_status_step_and_attempts() -> None:
    client = FakeClient()

    applied = asyncio.run(
        _repository(client).apply_processing(
            make_document(),
            status=FileStatus.EXTRACTING,
            current_step=ProcessingStep.EXTRACT,
            attempts=1,
            started_at=NOW,
            at=NOW,
        )
    )

    assert applied is True
    _, kwargs = client.calls[0]
    values = kwargs["ExpressionAttributeValues"]
    assert values[":status"] == {"S": "EXTRACTING"}
    assert values[":current"] == {"S": "EXTRACT"}
    assert values[":attempts"] == {"N": "1"}
    assert values[":startedAt"] == {"S": "2026-12-02T10:00:00Z"}
    assert values[":version"] == {"N": "1"}
    assert "#startedAt = :startedAt" in kwargs["UpdateExpression"]
    assert "attribute_not_exists(#archived)" in kwargs["ConditionExpression"]
    assert kwargs["Key"] == {"PK": {"S": "doc-1"}, "SK": {"S": "v1"}}
    _assert_every_expression_name_is_defined(kwargs)


def test_apply_processing_never_regresses_an_indexing_status() -> None:
    client = FakeClient()

    applied = asyncio.run(
        _repository(client).apply_processing(
            make_document(),
            status=FileStatus.PROCESSED,
            current_step=None,
            attempts=1,
            started_at=NOW,
            at=NOW,
        )
    )

    assert applied is True
    _, kwargs = client.calls[0]
    condition = kwargs["ConditionExpression"]
    assert "#status <> :indexing" in condition
    assert "#status <> :indexed" in condition
    values = kwargs["ExpressionAttributeValues"]
    assert values[":indexing"] == {"S": "INDEXING"}
    assert values[":indexed"] == {"S": "INDEXED"}
    _assert_every_expression_name_is_defined(kwargs)


def test_mark_quarantined_writes_the_reason() -> None:
    client = FakeClient()

    quarantined = asyncio.run(
        _repository(client).mark_quarantined(
            make_document(),
            reason_code="PDF_ENCRYPTED",
            at=NOW,
        )
    )

    assert quarantined is True
    _, kwargs = client.calls[0]
    values = kwargs["ExpressionAttributeValues"]
    assert values[":status"] == {"S": "QUARANTINED"}
    assert values[":reason"] == {"S": "PDF_ENCRYPTED"}
    assert values[":none"] == {"NULL": True}
    _assert_every_expression_name_is_defined(kwargs)


def test_conditional_update_failure_returns_false() -> None:
    client = FakeClient(update_error=client_error("ConditionalCheckFailedException", 400))

    applied = asyncio.run(
        _repository(client).apply_processing(
            make_document(),
            status=FileStatus.PROCESSED,
            current_step=None,
            attempts=1,
            started_at=NOW,
            at=NOW,
        )
    )

    assert applied is False


def test_store_error_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalServerError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_repository(client).get("doc-1", 1))
