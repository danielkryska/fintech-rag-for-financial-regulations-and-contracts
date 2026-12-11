from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from botocore.exceptions import ClientError
from retrieve_fakes import MSG_ID

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.retrieve_rerank.repositories.audit import RetrievalAuditRepository, audit_key
from rag.retrieve_rerank.repositories.queue import ContextQueueRepository

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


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
        self, *, put_error: Exception | None = None, send_error: Exception | None = None
    ) -> None:
        self.put_error = put_error
        self.send_error = send_error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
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


def _audit(client: FakeClient) -> RetrievalAuditRepository:
    return RetrievalAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="retrieval",
        outcome="ok",
        msg_id=MSG_ID,
        actor_id="u-1042",
        counts={"passages": 1},
        occurred_at=NOW,
    )


def test_the_audit_key_follows_the_adr_template() -> None:
    assert audit_key("acme", MSG_ID, NOW) == (f"audit/acme/2026/12/09/{MSG_ID}/retrieval/1.json")


def test_the_audit_entry_is_written_insert_if_absent() -> None:
    client = FakeClient()

    asyncio.run(_audit(client).write(_entry()))

    operation, kwargs = client.calls[0]
    assert operation == "put_object"
    assert kwargs["Key"] == f"audit/acme/2026/12/09/{MSG_ID}/retrieval/1.json"
    assert kwargs["IfNoneMatch"] == "*"


def test_an_existing_audit_entry_is_success() -> None:
    asyncio.run(
        _audit(FakeClient(put_error=_client_error("PreconditionFailed", 412))).write(_entry())
    )


def test_an_audit_store_failure_is_transient() -> None:
    client = FakeClient(put_error=_client_error("InternalServerError"))

    with pytest.raises(TransientError):
        asyncio.run(_audit(client).write(_entry()))


def test_an_audit_entry_without_a_message_id_is_rejected() -> None:
    entry = AuditEntry(tenant="acme", stage="retrieval", occurred_at=NOW)

    with pytest.raises(PermanentError):
        asyncio.run(_audit(FakeClient()).write(entry))


def _queue(client: FakeClient, url: str = "http://queue/rag-context-builder.fifo"):
    return ContextQueueRepository(FakeSession(client), url)  # type: ignore[arg-type]


def test_the_context_message_carries_group_dedup_and_token() -> None:
    client = FakeClient()
    message = OutgoingMessage(
        queue="rag-context-builder.fifo",
        body={"msgId": MSG_ID},
        group_id=MSG_ID,
        dedup_id=MSG_ID,
        attributes={"Authorization": "Bearer context-token"},
    )

    asyncio.run(_queue(client).send(message))

    kwargs = client.calls[0][1]
    assert kwargs["QueueUrl"].endswith("rag-context-builder.fifo")
    assert kwargs["MessageGroupId"] == MSG_ID
    assert kwargs["MessageDeduplicationId"] == MSG_ID
    assert kwargs["MessageAttributes"]["Authorization"]["StringValue"] == ("Bearer context-token")


def test_a_missing_context_queue_url_is_a_configuration_error() -> None:
    with pytest.raises(PermanentError) as raised:
        asyncio.run(
            _queue(FakeClient(), "").send(
                OutgoingMessage(queue="rag-context-builder.fifo", body={})
            )
        )

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_context_queue_failure_is_transient() -> None:
    client = FakeClient(send_error=_client_error("ServiceUnavailable"))

    with pytest.raises(TransientError):
        asyncio.run(_queue(client).send(OutgoingMessage(queue="rag-context-builder.fifo", body={})))
