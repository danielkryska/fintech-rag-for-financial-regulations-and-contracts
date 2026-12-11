from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rag.commons.auth import Claims
from rag.commons.messaging import IncomingMessage, OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import Entitlements, QueryMessage
from rag.pii_hydration.business.pii_hydration import PiiHydrationService
from rag.pii_hydration.uow import PiiHydrationUnitOfWork
from rag.pii_worker.business.models import DetectedSpan, Layer
from rag.pii_worker.repositories.registry import RegistryEntity

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
MSG_ID = "0192f3a4-5b6c-7d8e-9f00-112233445566"
USER_ID = "u-1042"
TENANT = "acme"


def make_entitlements(**overrides: Any) -> Entitlements:
    values: dict[str, Any] = {
        "roles": ["user"],
        "scopes": ["chat"],
        "groups": ["/acme/geneva"],
        "classes": ["general", "client"],
    }
    values.update(overrides)
    return Entitlements(**values)


def make_claims(**overrides: Any) -> Claims:
    values: dict[str, Any] = {
        "sub": USER_ID,
        "iss": "http://localhost:8080/realms/rag",
        "aud": ("rag-pii-hydration",),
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
        "question": "When is the supplier not liable for Jan Kowalski?",
        "chatContext": [],
        "entityIds": [],
        "redactionCounts": {},
        "piiBlock": "",
        "fileIds": [],
    }
    values.update(overrides)
    return QueryMessage.model_validate(values)


def message(
    job: QueryMessage | None = None,
    *,
    bearer: str | None = "obo-token",
) -> IncomingMessage:
    body = (job or make_query_message()).model_dump_json(by_alias=True)
    attributes = {"Authorization": f"Bearer {bearer}"} if bearer is not None else {}
    return IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=body,
        attributes=attributes,
    )


def span(text: str, needle: str, entity_type: Any, *, layer: Any = None) -> DetectedSpan:
    start = text.index(needle)
    return DetectedSpan(
        start=start,
        end=start + len(needle),
        type=entity_type,
        score=0.99,
        layer=layer or Layer.NER,
    )


class FakeNer:
    def __init__(
        self,
        spans: list[list[DetectedSpan]] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.spans = spans
        self.error = error
        self.texts: list[str] = []

    async def detect(self, texts: Any) -> list[list[DetectedSpan]]:
        self.texts = list(texts)
        if self.error is not None:
            raise self.error
        if self.spans is not None:
            return self.spans
        return [[] for _ in self.texts]


class FakeRegistry:
    def __init__(
        self,
        candidates: list[RegistryEntity] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.candidates = list(candidates or [])
        self.error = error
        self.lookups: list[tuple[str, tuple[str, ...]]] = []

    async def lookup(self, tenant: str, keys: Any) -> list[RegistryEntity]:
        self.lookups.append((tenant, tuple(keys)))
        if self.error is not None:
            raise self.error
        key_set = set(keys)
        return [candidate for candidate in self.candidates if candidate.keys & key_set]

    async def find_or_create(self, tenant: str, entities: Any) -> list[RegistryEntity]:
        raise AssertionError("hydration must not create persistent corpus entities")


class FakePiiBlock:
    def __init__(self, block: str = "OPAQUE-BLOCK", *, error: Exception | None = None) -> None:
        self.block = block
        self.error = error
        self.calls: list[tuple[str, dict[str, str]]] = []

    async def encrypt(self, tenant: str, values: Any) -> str:
        self.calls.append((tenant, dict(values)))
        if self.error is not None:
            raise self.error
        return self.block if values else ""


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
    def __init__(self, value: str = "query-prep-token", *, error: Exception | None = None) -> None:
        self.token = value
        self.error = error
        self.calls: list[str] = []

    async def __call__(self, subject: str) -> str:
        self.calls.append(subject)
        if self.error is not None:
            raise self.error
        return self.token


@dataclass
class Harness:
    service: Any
    ner: FakeNer
    registry: FakeRegistry
    pii_block: FakePiiBlock
    audit: FakeAudit
    queue: FakeQueue
    verify: FakeVerify
    exchange: FakeExchange


def harness(  # noqa: PLR0913 - one test harness with every collaborator
    *,
    ner: FakeNer | None = None,
    registry: FakeRegistry | None = None,
    pii_block: FakePiiBlock | None = None,
    audit: FakeAudit | None = None,
    queue: FakeQueue | None = None,
    verify: FakeVerify | None = None,
    exchange: FakeExchange | None = None,
) -> Harness:
    ner = ner or FakeNer()
    registry = registry or FakeRegistry()
    pii_block = pii_block or FakePiiBlock()
    audit = audit or FakeAudit()
    queue = queue or FakeQueue()
    verify = verify or FakeVerify()
    exchange = exchange or FakeExchange()

    def unit_of_work() -> PiiHydrationUnitOfWork:
        return PiiHydrationUnitOfWork(audit, queue)  # type: ignore[arg-type]

    service = PiiHydrationService(
        ner,  # type: ignore[arg-type]
        registry,  # type: ignore[arg-type]
        pii_block,  # type: ignore[arg-type]
        unit_of_work,
        verify,
        exchange,
    )
    return Harness(
        service=service,
        ner=ner,
        registry=registry,
        pii_block=pii_block,
        audit=audit,
        queue=queue,
        verify=verify,
        exchange=exchange,
    )


def body_json(job: QueryMessage) -> str:
    return json.dumps(job.model_dump(by_alias=True), separators=(",", ":"))


__all__ = [
    "MSG_ID",
    "NOW",
    "TENANT",
    "USER_ID",
    "FakeAudit",
    "FakeExchange",
    "FakeNer",
    "FakePiiBlock",
    "FakeQueue",
    "FakeRegistry",
    "FakeVerify",
    "Harness",
    "body_json",
    "harness",
    "make_claims",
    "make_entitlements",
    "make_query_message",
    "message",
    "span",
]
