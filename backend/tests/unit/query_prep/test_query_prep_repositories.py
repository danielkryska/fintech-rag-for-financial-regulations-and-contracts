from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError
from query_prep_fakes import MSG_ID

from rag.commons.uow import AuditEntry
from rag.query_prep.repositories.audit import QueryPrepAuditRepository
from rag.query_prep.repositories.queue import RetrieveQueueRepository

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


def _audit(client: FakeClient) -> QueryPrepAuditRepository:
    return QueryPrepAuditRepository(FakeSession(client), "rag-audit")  # type: ignore[arg-type]


def _entry() -> AuditEntry:
    return AuditEntry(
        tenant="acme",
        stage="query-preparation",
        outcome="ok",
        msg_id=MSG_ID,
        actor_id="u-1042",
        counts={"prepared": 1},
        occurred_at=NOW,
    )


def _queue(client: FakeClient, url: str = "http://queue/rag-retrieve.fifo"):
    return RetrieveQueueRepository(FakeSession(client), url)  # type: ignore[arg-type]
