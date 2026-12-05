from __future__ import annotations

import asyncio

import pytest
from orchestrator_fakes import NOW, FakeClient, FakeSession, client_error, make_record

from rag.commons.errors import TransientError
from rag.contracts.dtos import FileStatus, ProcessingStep
from rag.orchestrator.repositories.processing import ProcessingRepository

TABLE = "rag-temp-meta"


def _repository(client: FakeClient) -> ProcessingRepository:
    return ProcessingRepository(FakeSession(client), TABLE, ttl_days=7)  # type: ignore[arg-type]


def test_item_shape_round_trips_the_processing_record() -> None:
    record = make_record(
        completed_steps=(ProcessingStep.REGISTER, ProcessingStep.EXTRACT),
        current_step=ProcessingStep.REDACT,
        status=FileStatus.REDACTING,
    )
    repository = _repository(FakeClient())

    item = repository.to_item(record)
    parsed = repository.from_item(item)

    assert item["PK"] == {"S": "doc-1#1"}
    assert item["status"] == {"S": "REDACTING"}
    assert item["currentStep"] == {"S": "REDACT"}
    assert item["completedSteps"] == {"L": [{"S": "REGISTER"}, {"S": "EXTRACT"}]}
    assert item["ttl"]["N"] == str(int(NOW.timestamp()) + 7 * 86_400)
    assert parsed == record


def test_create_is_create_only() -> None:
    client = FakeClient()

    created = asyncio.run(_repository(client).create(make_record()))

    assert created is True
    _, kwargs = client.calls[0]
    assert kwargs["ConditionExpression"] == "attribute_not_exists(PK)"
    assert kwargs["TableName"] == TABLE


def test_conditional_create_failure_returns_false() -> None:
    client = FakeClient(put_error=client_error("ConditionalCheckFailedException", 400))

    created = asyncio.run(_repository(client).create(make_record()))

    assert created is False


def test_get_returns_none_when_the_item_is_absent() -> None:
    repository = _repository(FakeClient(get_response={}))

    assert asyncio.run(repository.get("doc-1", 1)) is None


def test_get_parses_the_item() -> None:
    record = make_record()
    repository = _repository(FakeClient(get_response={"Item": repository_item(record)}))

    parsed = asyncio.run(repository.get("doc-1", 1))

    assert parsed == record


def test_advance_is_a_conditional_step_write() -> None:
    client = FakeClient()
    record = make_record()

    advanced = asyncio.run(
        _repository(client).advance(
            record,
            expected_step=ProcessingStep.EXTRACT,
            next_step=ProcessingStep.REDACT,
            next_status=FileStatus.REDACTING,
            at=NOW,
        )
    )

    assert advanced is True
    _, kwargs = client.calls[0]
    assert kwargs["ConditionExpression"] == (
        "attribute_exists(PK) AND #current = :expected AND #status <> :quarantined"
    )
    assert "REMOVE #reasonCode, #completedAt" in kwargs["UpdateExpression"]
    assert kwargs["ExpressionAttributeValues"][":nextStep"] == {"S": "REDACT"}
    assert kwargs["ExpressionAttributeValues"][":status"] == {"S": "REDACTING"}
    assert kwargs["ExpressionAttributeValues"][":expected"] == {"S": "EXTRACT"}


def test_advance_conditional_failure_returns_false() -> None:
    client = FakeClient(update_error=client_error("ConditionalCheckFailedException", 400))

    advanced = asyncio.run(
        _repository(client).advance(
            make_record(),
            expected_step=ProcessingStep.EXTRACT,
            next_step=ProcessingStep.REDACT,
            next_status=FileStatus.REDACTING,
            at=NOW,
        )
    )

    assert advanced is False


def test_mark_quarantined_writes_the_reason_and_clears_the_step() -> None:
    client = FakeClient()

    quarantined = asyncio.run(
        _repository(client).mark_quarantined(
            make_record(),
            expected_step=ProcessingStep.EXTRACT,
            reason_code="PDF_ENCRYPTED",
            at=NOW,
        )
    )

    assert quarantined is True
    _, kwargs = client.calls[0]
    assert kwargs["ExpressionAttributeValues"][":quarantined"] == {"S": "QUARANTINED"}
    assert kwargs["ExpressionAttributeValues"][":reason"] == {"S": "PDF_ENCRYPTED"}
    assert kwargs["ExpressionAttributeValues"][":none"] == {"NULL": True}


def test_mark_completed_sets_processed_and_clears_the_state() -> None:
    client = FakeClient()

    completed = asyncio.run(
        _repository(client).mark_completed(
            make_record(current_step=ProcessingStep.PROMOTE),
            expected_step=ProcessingStep.PROMOTE,
            at=NOW,
        )
    )

    assert completed is True
    _, kwargs = client.calls[0]
    assert kwargs["ExpressionAttributeValues"][":processed"] == {"S": "PROCESSED"}
    assert kwargs["ExpressionAttributeValues"][":quarantined"] == {"S": "QUARANTINED"}
    assert "completedSteps" in str(kwargs["ExpressionAttributeNames"])
    assert "REMOVE #reasonCode" in kwargs["UpdateExpression"]


def test_get_store_error_is_transient() -> None:
    client = FakeClient(get_error=client_error("InternalServerError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_repository(client).get("doc-1", 1))


def repository_item(record) -> dict:
    repository = _repository(FakeClient())
    return repository.to_item(record)
