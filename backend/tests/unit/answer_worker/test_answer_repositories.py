from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from answer_fakes import CHUNK1, MSG_ID
from botocore.exceptions import ClientError
from redis.exceptions import ConnectionError as RedisConnectionError

from rag.answer_worker.business.models import AnswerAuditRecord
from rag.answer_worker.repositories.audit import AnswerAuditRepository, audit_key
from rag.answer_worker.repositories.quota import AnswerUsageRepository
from rag.answer_worker.repositories.stream import AnswerStreamRepository
from rag.commons.errors import ErrorCode, TransientError
from rag.contracts.dtos import StreamEvent

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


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
        xadd_error: Exception | None = None,
        put_error: Exception | None = None,
        transact_error: Exception | None = None,
    ) -> None:
        self.xadd_error = xadd_error
        self.put_error = put_error
        self.transact_error = transact_error
        self.calls: list[tuple[str, Any]] = []
        self.exists_value = False

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def xadd(self, name: str, fields: dict[str, Any], **kwargs: Any) -> str:
        self.calls.append(("xadd", (name, fields, kwargs)))
        if self.xadd_error is not None:
            raise self.xadd_error
        return "1730000000000-0"

    async def exists(self, key: str) -> int:
        self.calls.append(("exists", key))
        return 1 if self.exists_value else 0

    async def expire(self, key: str, ttl: int) -> int:
        self.calls.append(("expire", (key, ttl)))
        return 1

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def transact_write_items(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("transact_write_items", kwargs))
        if self.transact_error is not None:
            raise self.transact_error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def test_the_stream_repository_writes_an_event_with_maxlen() -> None:
    client = FakeClient()
    repository = AnswerStreamRepository(
        "redis://valkey:6379/0",
        maxlen=2000,
        stream_ttl_seconds=3600,
        client=client,
    )
    event = StreamEvent(msgId=MSG_ID, seq=1, type="status", status="generating")

    entry_id = asyncio.run(repository.xadd(event))

    assert entry_id == "1730000000000-0"
    name, fields, kwargs = client.calls[0][1]
    assert name == f"answer:{MSG_ID}"
    assert "generating" in fields["data"]
    assert kwargs["maxlen"] == 2000
    assert kwargs["approximate"] is True


class LoopBoundClient(FakeClient):
    def __init__(self) -> None:
        super().__init__()
        self.loop = asyncio.get_running_loop()

    async def xadd(self, name: str, fields: dict[str, Any], **kwargs: Any) -> str:
        assert asyncio.get_running_loop() is self.loop
        return await super().xadd(name, fields, **kwargs)


def test_the_stream_client_is_created_for_each_event_loop() -> None:
    created: list[LoopBoundClient] = []

    def factory() -> LoopBoundClient:
        client = LoopBoundClient()
        created.append(client)
        return client

    repository = AnswerStreamRepository(
        "redis://valkey:6379/0",
        maxlen=2000,
        stream_ttl_seconds=3600,
        client_factory=factory,
    )
    event = StreamEvent(msgId=MSG_ID, seq=1, type="status", status="generating")

    asyncio.run(repository.xadd(event))
    asyncio.run(repository.xadd(event))

    assert len(created) == 2
    assert all(client.calls for client in created)


def test_the_stream_repository_reads_the_cancel_key_and_sets_the_ttl() -> None:
    client = FakeClient()
    repository = AnswerStreamRepository(
        "redis://valkey:6379/0",
        maxlen=2000,
        stream_ttl_seconds=3600,
        client=client,
    )
    client.exists_value = True

    assert asyncio.run(repository.is_cancelled(MSG_ID)) is True
    asyncio.run(repository.expire(MSG_ID))

    assert client.calls[0][1] == f"cancel:{MSG_ID}"
    assert client.calls[1][1] == (f"answer:{MSG_ID}", 3600)


def test_a_redis_failure_is_transient() -> None:
    client = FakeClient(xadd_error=RedisConnectionError("down"))
    repository = AnswerStreamRepository(
        "redis://valkey:6379/0",
        maxlen=2000,
        stream_ttl_seconds=3600,
        client=client,
    )

    with pytest.raises(TransientError):
        asyncio.run(
            repository.xadd(StreamEvent(msgId=MSG_ID, seq=1, type="status", status="generating"))
        )


def _record() -> AnswerAuditRecord:
    return AnswerAuditRecord(
        tenant="acme",
        outcome="ok",
        msg_id=MSG_ID,
        actor_id="u-1042",
        model="local-test-double",
        prompt_version="answer-v1",
        sources=[CHUNK1],
        tokens_in=10,
        tokens_out=5,
        cost_usd=0.0,
        risk_tier="standard",
        rehydrated=1,
        occurred_at=NOW,
    )


def _audit(client: FakeClient) -> AnswerAuditRepository:
    return AnswerAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def test_the_answer_audit_key_and_body() -> None:
    client = FakeClient()

    asyncio.run(_audit(client).write(_record()))

    kwargs = client.calls[0][1]
    assert kwargs["Key"] == f"audit/acme/2026/12/10/{MSG_ID}/answer/1.json"
    assert kwargs["IfNoneMatch"] == "*"
    assert b"local-test-double" in kwargs["Body"]


def test_an_existing_answer_audit_is_success() -> None:
    asyncio.run(
        _audit(FakeClient(put_error=_client_error("PreconditionFailed", 412))).write(_record())
    )


def test_an_answer_audit_failure_is_transient() -> None:
    with pytest.raises(TransientError):
        asyncio.run(
            _audit(FakeClient(put_error=_client_error("InternalServerError"))).write(_record())
        )


def test_the_answer_audit_key_follows_the_template() -> None:
    assert audit_key("acme", MSG_ID, NOW) == f"audit/acme/2026/12/10/{MSG_ID}/answer/1.json"


def _usage(client: FakeClient) -> AnswerUsageRepository:
    return AnswerUsageRepository(FakeSession(client), "rag-quota")  # type: ignore[arg-type]


def test_usage_is_written_as_one_idempotent_transaction() -> None:
    client = FakeClient()

    asyncio.run(
        _usage(client).add_usage(
            tenant="acme",
            user_id="u-1042",
            msg_id=MSG_ID,
            tokens_in=10,
            tokens_out=5,
            cost_usd=0.01,
            now=NOW,
        )
    )

    items = client.calls[0][1]["TransactItems"]
    assert len(items) == 3
    marker = items[0]["Put"]
    assert marker["Item"]["PK"] == {"S": f"M#{MSG_ID}"}
    assert marker["ConditionExpression"] == "attribute_not_exists(PK)"
    assert items[1]["Update"]["Key"] == {"PK": {"S": "U#acme#u-1042"}}
    assert items[2]["Update"]["Key"] == {"PK": {"S": "T#acme"}}
    assert "ADD" in items[1]["Update"]["UpdateExpression"]


def test_a_duplicate_usage_transaction_is_success() -> None:
    client = FakeClient(transact_error=_client_error("TransactionCanceledException"))

    asyncio.run(
        _usage(client).add_usage(
            tenant="acme",
            user_id="u-1042",
            msg_id=MSG_ID,
            tokens_in=10,
            tokens_out=5,
            cost_usd=0.01,
            now=NOW,
        )
    )


def test_a_usage_store_failure_is_transient() -> None:
    client = FakeClient(transact_error=_client_error("InternalServerError"))

    with pytest.raises(TransientError) as raised:
        asyncio.run(
            _usage(client).add_usage(
                tenant="acme",
                user_id="u-1042",
                msg_id=MSG_ID,
                tokens_in=10,
                tokens_out=5,
                cost_usd=0.01,
                now=NOW,
            )
        )

    assert raised.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE
