from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from rag.commons.auth import Claims
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import StreamEvent
from rag.edge_stream.business.service import EdgeStreamService
from rag.edge_stream.repositories.questions import QuestionRecord

MSG_ID = "0192f3a4-5b6c-7d8e-9f00-112233445566"
USER_ID = "u-1042"
TENANT = "acme"
CHUNK1 = "0000000000000001"


def make_claims(**overrides: Any) -> Claims:
    values: dict[str, Any] = {
        "sub": USER_ID,
        "iss": "http://localhost:8080/realms/rag",
        "aud": ("rag-edge",),
        "exp": 1_800_000_000,
        "nbf": 1_700_000_000,
        "azp": "rag-web",
        "tenant": TENANT,
        "roles": ("user",),
        "groups": ("/acme/geneva",),
        "scope": "chat",
    }
    values.update(overrides)
    return Claims(**values)


def question(**overrides: Any) -> QuestionRecord:
    values: dict[str, Any] = {
        "msg_id": MSG_ID,
        "user_id": USER_ID,
        "tenant": TENANT,
        "status": "accepted",
    }
    values.update(overrides)
    return QuestionRecord(**values)


def event(seq: int, event_type: str = "status", **fields: Any) -> StreamEvent:
    values: dict[str, Any] = {"msgId": MSG_ID, "seq": seq, "type": event_type}
    values.update(fields)
    return StreamEvent.model_validate(values)


class FakeQuestions:
    def __init__(self, record: QuestionRecord | None = None) -> None:
        self.record = record if record is not None else question()
        self.calls: list[str] = []

    async def get(self, msg_id: str) -> QuestionRecord | None:
        self.calls.append(msg_id)
        return self.record


class FakeQuota:
    def __init__(self, decision: str = "allow", *, error: Exception | None = None) -> None:
        self.decision = decision
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def check(self, tenant: str, user_id: str) -> str:
        self.calls.append((tenant, user_id))
        if self.error is not None:
            raise self.error
        return self.decision


class FakeStream:
    def __init__(
        self,
        batches: list[list[tuple[str, str]]] | None = None,
        *,
        ping_error: Exception | None = None,
        read_error: Exception | None = None,
    ) -> None:
        self.batches = list(batches or [])
        self.ping_error = ping_error
        self.read_error = read_error
        self.pings = 0
        self.reads: list[tuple[str, str, int]] = []
        self.cancels: list[tuple[str, int]] = []

    async def ping(self) -> None:
        self.pings += 1
        if self.ping_error is not None:
            raise self.ping_error

    async def read(self, msg_id: str, last_id: str, *, block_ms: int) -> list[tuple[str, str]]:
        self.reads.append((msg_id, last_id, block_ms))
        if self.read_error is not None:
            raise self.read_error
        return self.batches.pop(0) if self.batches else []

    async def set_cancel(self, msg_id: str, ttl_seconds: int) -> None:
        self.cancels.append((msg_id, ttl_seconds))


class FakeAudit:
    def __init__(self) -> None:
        self.entries: list[tuple[AuditEntry, str]] = []

    async def write(self, entry: AuditEntry, *, kind: str) -> None:
        self.entries.append((entry, kind))


class FakeVerify:
    def __init__(self, claims: Claims | None = None, *, error: Exception | None = None) -> None:
        self.claims = claims or make_claims()
        self.error = error
        self.calls: list[str] = []

    async def __call__(self, token: str) -> Claims:
        self.calls.append(token)
        if self.error is not None:
            raise self.error
        return self.claims


@dataclass
class Harness:
    service: EdgeStreamService
    questions: FakeQuestions
    quota: FakeQuota
    stream: FakeStream
    audit: FakeAudit
    verify: FakeVerify


def harness(  # noqa: PLR0913 - one test harness with every collaborator
    *,
    questions: FakeQuestions | None = None,
    quota: FakeQuota | None = None,
    stream: FakeStream | None = None,
    audit: FakeAudit | None = None,
    verify: FakeVerify | None = None,
    idle_timeout_seconds: int = 30,
    keepalive_seconds: int = 10,
    block_ms: int = 15_000,
    cancel_ttl_seconds: int = 3_600,
    clock: Callable[[], float] = time.monotonic,
) -> Harness:
    questions = questions or FakeQuestions()
    quota = quota or FakeQuota()
    stream = stream or FakeStream()
    audit = audit or FakeAudit()
    verify = verify or FakeVerify()

    service = EdgeStreamService(
        questions,  # type: ignore[arg-type]
        quota,  # type: ignore[arg-type]
        stream,  # type: ignore[arg-type]
        audit,  # type: ignore[arg-type]
        verify,
        idle_timeout_seconds=idle_timeout_seconds,
        keepalive_seconds=keepalive_seconds,
        block_ms=block_ms,
        cancel_ttl_seconds=cancel_ttl_seconds,
        clock=clock,
    )
    return Harness(
        service=service,
        questions=questions,
        quota=quota,
        stream=stream,
        audit=audit,
        verify=verify,
    )
