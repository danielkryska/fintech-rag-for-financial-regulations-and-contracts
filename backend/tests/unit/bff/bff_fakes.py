from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rag.bff.models import FeedbackRecord, QuestionRecord
from rag.commons.auth import Entitlements
from rag.commons.messaging import OutgoingMessage
from rag.commons.uow import AuditEntry

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
MSG_ID = "0192f3a4-5b6c-7d8e-9f00-112233445566"


def make_entitlements(**overrides: Any) -> Entitlements:
    values: dict[str, Any] = {
        "user_id": "u-1017",
        "tenant": "acme",
        "roles": frozenset({"user"}),
        "groups": frozenset({"/acme/geneva"}),
    }
    values.update(overrides)
    return Entitlements(**values)


class FakeEntitlements:
    def __init__(
        self,
        entitlements: Entitlements | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.entitlements = entitlements or make_entitlements()
        self.error = error
        self.calls: list[str] = []

    async def resolve(self, user_id: str) -> Entitlements:
        self.calls.append(user_id)
        if self.error is not None:
            raise self.error
        return self.entitlements


class FakeQuota:
    def __init__(
        self,
        *,
        reserved: bool = True,
        error: Exception | None = None,
    ) -> None:
        self.reserved = reserved
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def try_reserve(
        self,
        *,
        tenant: str,
        user_id: str,
        tokens: int,
        now: float,
    ) -> bool:
        self.calls.append({"tenant": tenant, "user_id": user_id, "tokens": tokens, "now": now})
        if self.error is not None:
            raise self.error
        return self.reserved


class FakeQuestions:
    def __init__(self, records: list[QuestionRecord] | None = None) -> None:
        self.records: list[QuestionRecord] = list(records or [])

    async def put(self, record: QuestionRecord) -> None:
        self.records.append(record)

    async def get(self, msg_id: str) -> QuestionRecord | None:
        for record in self.records:
            if record.msg_id == msg_id:
                return record
        return None


class FakeFeedback:
    def __init__(self) -> None:
        self.records: list[FeedbackRecord] = []

    async def put(self, record: FeedbackRecord) -> None:
        self.records.append(record)


class FakeAudit:
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    async def write(self, entry: AuditEntry) -> None:
        self.entries.append(entry)


class FakeQueue:
    def __init__(self) -> None:
        self.messages: list[OutgoingMessage] = []

    async def send(self, message: OutgoingMessage) -> None:
        self.messages.append(message)


class FakeExchange:
    def __init__(
        self,
        value: str = "exchanged-token",
        *,
        error: Exception | None = None,
    ) -> None:
        self.token = value
        self.error = error
        self.calls: list[str] = []

    async def __call__(self, subject: str) -> str:
        self.calls.append(subject)
        if self.error is not None:
            raise self.error
        return self.token


class FixedClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Harness:
    service: Any
    entitlements: FakeEntitlements
    quota: FakeQuota
    questions: FakeQuestions
    audit: FakeAudit
    queue: FakeQueue
    exchange: FakeExchange
