from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from rag.commons.auth import Claims
from rag.commons.messaging import IncomingMessage, OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import Entitlements, QueryMessage
from rag.query_prep.business.glossary import GlossarySnapshot
from rag.query_prep.business.risk_rules import Classifier, heuristic_classifier
from rag.query_prep.business.service import QueryPreparationService
from rag.query_prep.uow import QueryPrepUnitOfWork

MSG_ID = "0192f3a4-5b6c-7d8e-9f00-112233445566"
USER_ID = "u-1042"
TENANT = "acme"


def make_entitlements(**overrides: Any) -> Entitlements:
    values: dict[str, Any] = {
        "roles": ["user"],
        "scopes": ["chat"],
        "groups": ["/acme/geneva"],
        "classes": ["general", "regulated", "client"],
    }
    values.update(overrides)
    return Entitlements(**values)


def make_claims(**overrides: Any) -> Claims:
    values: dict[str, Any] = {
        "sub": USER_ID,
        "iss": "http://localhost:8080/realms/rag",
        "aud": ("rag-query-prep",),
        "exp": 1_800_000_000,
        "nbf": 1_700_000_000,
        "azp": "rag-bff",
        "tenant": TENANT,
        "roles": ("user",),
        "groups": ("/acme/geneva",),
        "scope": "chat",
    }
    values.update(overrides)
    return Claims(**values)


def make_query_message(**overrides: Any) -> QueryMessage:
    values: dict[str, Any] = {
        "msgId": MSG_ID,
        "userId": USER_ID,
        "tenant": TENANT,
        "entitlements": make_entitlements(),
        "mode": "normal",
        "evaluation": False,
        "question": "What is the deadline for KYC documents?",
        "chatContext": [],
        "entityIds": [],
        "redactionCounts": {},
        "piiBlock": "OPAQUE-PII-BLOCK",
        "fileIds": [],
    }
    values.update(overrides)
    return QueryMessage.model_validate(values)


def message(
    job: QueryMessage | None = None, *, bearer: str | None = "obo-token"
) -> IncomingMessage:
    body = (job or make_query_message()).model_dump_json(by_alias=True)
    attributes = {"Authorization": f"Bearer {bearer}"} if bearer is not None else {}
    return IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=body,
        attributes=attributes,
    )


def raw_message(payload: dict[str, Any], *, bearer: str = "obo-token") -> IncomingMessage:
    return IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=json.dumps(payload),
        attributes={"Authorization": f"Bearer {bearer}"},
    )


class FakeAudit:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.entries: list[AuditEntry] = []
        self.error = error

    async def write(self, entry: AuditEntry) -> None:
        if self.error is not None:
            raise self.error
        self.entries.append(entry)


class FakeQueue:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.messages: list[OutgoingMessage] = []
        self.error = error

    async def send(self, message: OutgoingMessage) -> None:
        if self.error is not None:
            raise self.error
        self.messages.append(message)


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


class FakeExchange:
    def __init__(self, value: str = "retrieve-token", *, error: Exception | None = None) -> None:
        self.token = value
        self.error = error
        self.calls: list[str] = []

    async def __call__(self, subject: str) -> str:
        self.calls.append(subject)
        if self.error is not None:
            raise self.error
        return self.token


class FakeGlossary:
    def __init__(
        self,
        entries: dict[str, str] | None = None,
        *,
        version: int = 1,
        error: Exception | None = None,
    ) -> None:
        self.entries = entries or {}
        self.version = version
        self.error = error
        self.calls: list[tuple[str, ...]] = []

    async def __call__(self, acronyms: tuple[str, ...]) -> GlossarySnapshot:
        self.calls.append(tuple(acronyms))
        if self.error is not None:
            raise self.error
        matched = {
            acronym: self.entries[acronym] for acronym in acronyms if acronym in self.entries
        }
        return GlossarySnapshot(version=self.version, entries=matched)


class FixedClassifier:
    def __init__(self, tier: str, confidence: float) -> None:
        self.tier = tier
        self.confidence = confidence
        self.calls: list[str] = []

    def __call__(self, question: str) -> tuple[str, float]:
        self.calls.append(question)
        return self.tier, self.confidence  # type: ignore[return-value]


@dataclass
class Harness:
    service: QueryPreparationService
    audit: FakeAudit
    queue: FakeQueue
    verify: FakeVerify
    exchange: FakeExchange
    glossary: FakeGlossary


def harness(  # noqa: PLR0913 - one test harness with every collaborator
    *,
    audit: FakeAudit | None = None,
    queue: FakeQueue | None = None,
    verify: FakeVerify | None = None,
    exchange: FakeExchange | None = None,
    glossary: FakeGlossary | None = None,
    classifier: Classifier | None = None,
    threshold: float = 0.6,
) -> Harness:
    audit = audit or FakeAudit()
    queue = queue or FakeQueue()
    verify = verify or FakeVerify()
    exchange = exchange or FakeExchange()
    glossary = glossary or FakeGlossary()

    def unit_of_work() -> QueryPrepUnitOfWork:
        return QueryPrepUnitOfWork(audit, queue)  # type: ignore[arg-type]

    service = QueryPreparationService(
        unit_of_work,
        verify,
        exchange,
        load_glossary=glossary,
        classifier=classifier or heuristic_classifier,
        threshold=threshold,
    )
    return Harness(
        service=service,
        audit=audit,
        queue=queue,
        verify=verify,
        exchange=exchange,
        glossary=glossary,
    )
