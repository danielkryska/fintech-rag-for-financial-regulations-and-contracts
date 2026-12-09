from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from bff_fakes import MSG_ID
from botocore.exceptions import ClientError

from rag.bff.models import QuestionRecord
from rag.bff.repositories.questions import QuestionsRepository
from rag.bff.repositories.queue import HydrationQueueRepository
from rag.bff.repositories.quota import QuotaRepository, tenant_key, user_key
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "synthetic"}}, "Operation")


class FakeClient:
    def __init__(
        self,
        *,
        update_error: Exception | None = None,
        put_error: Exception | None = None,
        send_error: Exception | None = None,
    ) -> None:
        self.update_error = update_error
        self.put_error = put_error
        self.send_error = send_error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("update_item", kwargs))
        if self.update_error is not None:
            raise self.update_error
        return {}

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_item", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("send_message", kwargs))
        if self.send_error is not None:
            raise self.send_error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def _quota(client: FakeClient) -> QuotaRepository:
    return QuotaRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-quota",
        user_capacity=50_000,
        user_refill_per_second=2.3,
        tenant_capacity=2_000_000,
        tenant_refill_per_second=60.0,
    )


def test_quota_reserves_the_user_then_the_tenant_bucket() -> None:
    client = FakeClient()

    reserved = asyncio.run(
        _quota(client).try_reserve(tenant="acme", user_id="u-1", tokens=1_000, now=100.0)
    )

    assert reserved is True
    assert [call[1]["Key"]["PK"] for call in client.calls] == [
        {"S": "U#acme#u-1"},
        {"S": "T#acme"},
    ]
    assert user_key("acme", "u-1") == "U#acme#u-1"
    assert tenant_key("acme") == "T#acme"


def test_quota_update_is_one_conditional_refill_and_debit() -> None:
    client = FakeClient()

    asyncio.run(_quota(client).try_reserve(tenant="acme", user_id="u-1", tokens=1_000, now=100.0))

    kwargs = client.calls[0][1]
    assert "if_not_exists(#tokens, :capacity)" in kwargs["UpdateExpression"]
    assert "- :tokens" in kwargs["UpdateExpression"]
    assert ">= :tokens" in kwargs["ConditionExpression"]
    assert kwargs["ExpressionAttributeValues"][":tokens"] == {"N": "1000"}
    assert kwargs["ExpressionAttributeValues"][":capacity"] == {"N": "50000"}


def test_an_exhausted_user_bucket_does_not_touch_the_tenant_bucket() -> None:
    client = FakeClient(update_error=_client_error("ConditionalCheckFailedException"))

    reserved = asyncio.run(
        _quota(client).try_reserve(tenant="acme", user_id="u-1", tokens=1_000, now=100.0)
    )

    assert reserved is False
    assert len(client.calls) == 1


def test_an_exhausted_tenant_bucket_returns_false() -> None:
    class TenantExhausted(FakeClient):
        async def update_item(self, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(("update_item", kwargs))
            if len(self.calls) == 2:
                raise _client_error("ConditionalCheckFailedException")
            return {}

    client = TenantExhausted()

    reserved = asyncio.run(
        _quota(client).try_reserve(tenant="acme", user_id="u-1", tokens=1_000, now=100.0)
    )

    assert reserved is False
    assert len(client.calls) == 2


def test_a_quota_store_failure_is_transient() -> None:
    client = FakeClient(update_error=_client_error("ProvisionedThroughputExceededException"))

    with pytest.raises(TransientError) as raised:
        asyncio.run(
            _quota(client).try_reserve(tenant="acme", user_id="u-1", tokens=1_000, now=100.0)
        )

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


def _questions(client: FakeClient) -> QuestionsRepository:
    return QuestionsRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-questions",
        ttl_seconds=86_400,
    )


def test_question_record_shape_has_the_message_key_and_ttl() -> None:
    repository = _questions(FakeClient())
    record = QuestionRecord(
        msg_id=MSG_ID,
        user_id="u-1017",
        tenant="acme",
        created_at=NOW,
        status="accepted",
    )

    item = repository.to_item(record)

    assert item["PK"] == {"S": MSG_ID}
    assert item["userId"] == {"S": "u-1017"}
    assert item["tenant"] == {"S": "acme"}
    assert item["status"] == {"S": "accepted"}
    assert item["expiresAt"] == {"N": str(int(NOW.timestamp()) + 86_400)}


def test_question_record_is_written_with_put_item() -> None:
    client = FakeClient()
    record = QuestionRecord(
        msg_id=MSG_ID,
        user_id="u-1017",
        tenant="acme",
        created_at=NOW,
    )

    asyncio.run(_questions(client).put(record))

    assert client.calls[0][0] == "put_item"
    assert client.calls[0][1]["TableName"] == "rag-questions"


def test_a_questions_store_failure_is_transient() -> None:
    client = FakeClient(put_error=_client_error("InternalServerError"))
    record = QuestionRecord(msg_id=MSG_ID, user_id="u-1017", tenant="acme", created_at=NOW)

    with pytest.raises(TransientError):
        asyncio.run(_questions(client).put(record))


def test_the_hydration_message_carries_the_group_dedup_and_attributes() -> None:
    client = FakeClient()
    repository = HydrationQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "http://localhost:4566/000000000000/rag-pii-hydration.fifo",
    )
    message = OutgoingMessage(
        queue="rag-pii-hydration.fifo",
        body={"msgId": MSG_ID},
        group_id=MSG_ID,
        dedup_id=MSG_ID,
        attributes={"Authorization": "Bearer exchanged-token"},
    )

    asyncio.run(repository.send(message))

    kwargs = client.calls[0][1]
    assert kwargs["QueueUrl"].endswith("rag-pii-hydration.fifo")
    assert kwargs["MessageGroupId"] == MSG_ID
    assert kwargs["MessageDeduplicationId"] == MSG_ID
    assert kwargs["MessageAttributes"]["Authorization"]["StringValue"] == ("Bearer exchanged-token")


def test_a_missing_hydration_queue_url_is_a_configuration_error() -> None:
    repository = HydrationQueueRepository(FakeSession(FakeClient()), "")  # type: ignore[arg-type]

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.send(OutgoingMessage(queue="rag-pii-hydration.fifo", body={})))

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_hydration_queue_failure_is_transient() -> None:
    client = FakeClient(send_error=_client_error("ServiceUnavailable"))
    repository = HydrationQueueRepository(FakeSession(client), "http://queue")  # type: ignore[arg-type]

    with pytest.raises(TransientError):
        asyncio.run(repository.send(OutgoingMessage(queue="rag-pii-hydration.fifo", body={})))
