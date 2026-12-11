from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from botocore.exceptions import ClientError
from edge_fakes import MSG_ID, TENANT, USER_ID
from redis.exceptions import ConnectionError as RedisConnectionError

from rag.commons.errors import TransientError
from rag.commons.uow import AuditEntry
from rag.edge_stream.repositories.audit import StreamAuditRepository, audit_key
from rag.edge_stream.repositories.questions import QuestionRepository
from rag.edge_stream.repositories.quota import QuotaCheckRepository
from rag.edge_stream.repositories.stream import EdgeStreamRepository

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _client_error(code: str, status: int = 500) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


def _item(**values: Any) -> dict[str, Any]:
    return {name: {"S": value} for name, value in values.items()}


class FakeClient:
    def __init__(  # noqa: PLR0913 - one fake client with every failure hook
        self,
        *,
        items: dict[str, dict[str, Any]] | None = None,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
        xread_result: Any = None,
        xread_error: Exception | None = None,
        ping_error: Exception | None = None,
        set_error: Exception | None = None,
    ) -> None:
        self.items = dict(items or {})
        self.get_error = get_error
        self.put_error = put_error
        self.xread_result = xread_result
        self.xread_error = xread_error
        self.ping_error = ping_error
        self.set_error = set_error
        self.calls: list[tuple[str, Any]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_item", kwargs))
        if self.get_error is not None:
            raise self.get_error
        key = kwargs["Key"]["PK"]["S"]
        item = self.items.get(key)
        return {"Item": item} if item is not None else {}

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def ping(self) -> bool:
        self.calls.append(("ping", None))
        if self.ping_error is not None:
            raise self.ping_error
        return True

    async def xread(self, streams: dict[str, str], **kwargs: Any) -> Any:
        self.calls.append(("xread", (streams, kwargs)))
        if self.xread_error is not None:
            raise self.xread_error
        return self.xread_result

    async def set(self, key: str, value: str, **kwargs: Any) -> bool:
        self.calls.append(("set", (key, value, kwargs)))
        if self.set_error is not None:
            raise self.set_error
        return True


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client


def test_the_question_repository_reads_the_asker() -> None:
    client = FakeClient(
        items={
            MSG_ID: _item(
                PK=MSG_ID,
                userId=USER_ID,
                tenant=TENANT,
                status="accepted",
            )
        }
    )
    repository = QuestionRepository(FakeSession(client), "rag-questions")  # type: ignore[arg-type]

    record = asyncio.run(repository.get(MSG_ID))

    assert record is not None
    assert record.user_id == USER_ID
    assert record.tenant == TENANT
    assert client.calls[0][1]["ConsistentRead"] is True


def test_a_missing_question_is_none() -> None:
    repository = QuestionRepository(FakeSession(FakeClient()), "rag-questions")  # type: ignore[arg-type]

    assert asyncio.run(repository.get(MSG_ID)) is None


def test_a_question_store_failure_is_transient() -> None:
    client = FakeClient(get_error=_client_error("InternalServerError"))
    repository = QuestionRepository(FakeSession(client), "rag-questions")  # type: ignore[arg-type]

    with pytest.raises(TransientError):
        asyncio.run(repository.get(MSG_ID))


def _quota(client: FakeClient, now: float = 100.0) -> QuotaCheckRepository:
    return QuotaCheckRepository(
        FakeSession(client),  # type: ignore[arg-type]
        "rag-quota",
        user_capacity=50_000,
        user_refill_per_second=2.3,
        tenant_capacity=2_000_000,
        tenant_refill_per_second=60.0,
        clock=lambda: now,
    )


def test_missing_buckets_mean_the_full_quota() -> None:
    assert asyncio.run(_quota(FakeClient()).check(TENANT, USER_ID)) == "allow"


def test_an_empty_user_bucket_is_exhausted() -> None:
    client = FakeClient(
        items={f"U#{TENANT}#{USER_ID}": {"tokens": {"N": "0"}, "updatedAt": {"N": "100"}}}
    )

    assert asyncio.run(_quota(client, now=100.0).check(TENANT, USER_ID)) == "exhausted"


def test_lazy_refill_can_restore_the_bucket() -> None:
    client = FakeClient(
        items={
            f"U#{TENANT}#{USER_ID}": {"tokens": {"N": "0"}, "updatedAt": {"N": "90"}},
            f"T#{TENANT}": {"tokens": {"N": "1000"}, "updatedAt": {"N": "90"}},
        }
    )

    assert asyncio.run(_quota(client, now=100.0).check(TENANT, USER_ID)) == "allow"


def test_an_empty_tenant_bucket_is_exhausted() -> None:
    client = FakeClient(
        items={
            f"U#{TENANT}#{USER_ID}": {"tokens": {"N": "1000"}, "updatedAt": {"N": "100"}},
            f"T#{TENANT}": {"tokens": {"N": "0"}, "updatedAt": {"N": "100"}},
        }
    )

    assert asyncio.run(_quota(client, now=100.0).check(TENANT, USER_ID)) == "exhausted"


def test_a_usage_only_bucket_is_treated_as_full() -> None:
    client = FakeClient(
        items={
            f"U#{TENANT}#{USER_ID}": {"usedTokens": {"N": "10"}},
            f"T#{TENANT}": {"usedTokens": {"N": "10"}},
        }
    )

    assert asyncio.run(_quota(client, now=100.0).check(TENANT, USER_ID)) == "allow"


def test_a_quota_store_failure_is_transient() -> None:
    client = FakeClient(get_error=_client_error("InternalServerError"))

    with pytest.raises(TransientError):
        asyncio.run(_quota(client).check(TENANT, USER_ID))


def test_the_stream_repository_reads_entries_and_sets_cancel() -> None:
    client = FakeClient(
        xread_result=[
            (
                f"answer:{MSG_ID}",
                [("1-0", {"data": '{"msgId":"x"}'})],
            )
        ]
    )
    repository = EdgeStreamRepository("redis://valkey:6379/0", client=client)

    entries = asyncio.run(repository.read(MSG_ID, "0-0", block_ms=15000))
    asyncio.run(repository.set_cancel(MSG_ID, 3600))
    asyncio.run(repository.ping())

    assert entries == [("1-0", '{"msgId":"x"}')]
    streams, kwargs = client.calls[0][1]
    assert streams == {f"answer:{MSG_ID}": "0-0"}
    assert kwargs["block"] == 15000
    assert client.calls[1][1] == (f"cancel:{MSG_ID}", "1", {"ex": 3600})
    assert client.calls[2][0] == "ping"


def test_a_stream_store_failure_is_transient() -> None:
    client = FakeClient(xread_error=RedisConnectionError("down"))
    repository = EdgeStreamRepository("redis://valkey:6379/0", client=client)

    with pytest.raises(TransientError):
        asyncio.run(repository.read(MSG_ID, "0-0", block_ms=1000))


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant=TENANT,
        stage="stream",
        outcome="ok",
        msg_id=MSG_ID,
        actor_id=USER_ID,
        counts={"open": 1},
        occurred_at=NOW,
    )


def _audit(client: FakeClient) -> StreamAuditRepository:
    return StreamAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def test_the_stream_audit_key_and_body() -> None:
    client = FakeClient()

    asyncio.run(_audit(client).write(_entry(), kind="open"))

    kwargs = client.calls[0][1]
    assert kwargs["Key"] == f"audit/acme/2026/12/10/{MSG_ID}/stream/open.json"
    assert kwargs["IfNoneMatch"] == "*"


def test_an_existing_stream_audit_is_success() -> None:
    asyncio.run(
        _audit(FakeClient(put_error=_client_error("PreconditionFailed", 412))).write(
            _entry(), kind="open"
        )
    )


def test_a_stream_audit_failure_is_transient() -> None:
    with pytest.raises(TransientError):
        asyncio.run(
            _audit(FakeClient(put_error=_client_error("InternalServerError"))).write(
                _entry(), kind="open"
            )
        )


def test_the_stream_audit_key_follows_the_template() -> None:
    assert audit_key("acme", MSG_ID, NOW, "close") == (
        f"audit/acme/2026/12/10/{MSG_ID}/stream/close.json"
    )
