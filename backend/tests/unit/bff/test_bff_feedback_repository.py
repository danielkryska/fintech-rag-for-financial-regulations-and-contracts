from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from bff_fakes import MSG_ID, NOW
from botocore.exceptions import ClientError

from rag.bff.models import FeedbackRecord
from rag.bff.repositories.feedback import FeedbackRepository
from rag.bff.repositories.questions import QuestionsRepository
from rag.commons.errors import ErrorCode, TransientError


def _client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeClient:
    def __init__(
        self,
        *,
        item: dict[str, Any] | None = None,
        put_error: Exception | None = None,
        get_error: Exception | None = None,
    ) -> None:
        self.item = item
        self.put_error = put_error
        self.get_error = get_error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_item", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_item", kwargs))
        if self.get_error is not None:
            raise self.get_error
        return {"Item": self.item} if self.item is not None else {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _record() -> FeedbackRecord:
    return FeedbackRecord(
        msg_id=MSG_ID,
        user_id="u-1017",
        tenant="acme",
        rating="down",
        reason_code="WRONG_CLAUSE",
        updated_at=NOW,
    )


def test_the_feedback_item_uses_the_message_and_user_keys() -> None:
    repository = FeedbackRepository(FakeSession(FakeClient()), "rag-feedback")  # type: ignore[arg-type]

    item = repository.to_item(_record())

    assert item["PK"] == {"S": MSG_ID}
    assert item["SK"] == {"S": "u-1017"}
    assert item["tenant"] == {"S": "acme"}
    assert item["rating"] == {"S": "down"}
    assert item["reasonCode"] == {"S": "WRONG_CLAUSE"}
    assert "text" not in item
    assert "comment" not in item


def test_an_up_rating_omits_the_reason_code() -> None:
    repository = FeedbackRepository(FakeSession(FakeClient()), "rag-feedback")  # type: ignore[arg-type]
    record = FeedbackRecord(
        msg_id=MSG_ID,
        user_id="u-1017",
        tenant="acme",
        rating="up",
        reason_code=None,
        updated_at=NOW,
    )

    assert "reasonCode" not in repository.to_item(record)


def test_feedback_is_written_with_put_item() -> None:
    client = FakeClient()
    repository = FeedbackRepository(FakeSession(client), "rag-feedback")  # type: ignore[arg-type]

    asyncio.run(repository.put(_record()))

    assert client.calls[0][0] == "put_item"
    assert client.calls[0][1]["TableName"] == "rag-feedback"


def test_a_feedback_store_failure_is_transient() -> None:
    client = FakeClient(put_error=_client_error("InternalServerError"))
    repository = FeedbackRepository(FakeSession(client), "rag-feedback")  # type: ignore[arg-type]

    with pytest.raises(TransientError) as raised:
        asyncio.run(repository.put(_record()))

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def _question_item() -> dict[str, Any]:
    return {
        "PK": {"S": MSG_ID},
        "userId": {"S": "u-1017"},
        "tenant": {"S": "acme"},
        "createdAt": {"S": "2026-12-09T12:00:00Z"},
        "status": {"S": "accepted"},
    }


def test_the_question_repository_reads_the_asker() -> None:
    client = FakeClient(item=_question_item())
    repository = QuestionsRepository(FakeSession(client), "rag-questions")  # type: ignore[arg-type]

    record = asyncio.run(repository.get(MSG_ID))

    assert record is not None
    assert record.user_id == "u-1017"
    assert record.tenant == "acme"
    assert record.created_at == datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    assert client.calls[0][1]["ConsistentRead"] is True


def test_a_missing_question_is_none() -> None:
    repository = QuestionsRepository(FakeSession(FakeClient()), "rag-questions")  # type: ignore[arg-type]

    assert asyncio.run(repository.get(MSG_ID)) is None


def test_a_questions_store_failure_is_transient() -> None:
    client = FakeClient(get_error=_client_error("InternalServerError"))
    repository = QuestionsRepository(FakeSession(client), "rag-questions")  # type: ignore[arg-type]

    with pytest.raises(TransientError):
        asyncio.run(repository.get(MSG_ID))
