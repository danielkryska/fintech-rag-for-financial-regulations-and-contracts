from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from rag.commons.auth import Claims
from rag.commons.messaging import IncomingMessage, OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.context_builder.business.models import ChunkItem
from rag.context_builder.business.service import ContextBuilderService
from rag.context_builder.uow import ContextBuilderUnitOfWork
from rag.contracts.dtos import (
    ContextRequested,
    Entitlements,
    ProvisionalTier,
    RankedPassage,
    SearchFilters,
    SearchInfo,
)

MSG_ID = "0192f3a4-5b6c-7d8e-9f00-112233445566"
USER_ID = "u-1042"
TENANT = "acme"
C1 = "0000000000000001"
C2 = "0000000000000002"
P1 = "000000000000000a"
P2 = "000000000000000b"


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
        "aud": ("rag-context-builder",),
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


def _search() -> SearchInfo:
    return SearchInfo(
        filters=SearchFilters(
            tenant=TENANT,
            aclGroups=["/acme/geneva"],
            docClass=None,
            docIds=None,
        ),
        rerank="none",
        rewritten=False,
        top1=0.9,
        margin=0.1,
        degraded=[],
    )


def _passage(chunk_id: str = C1, parent_id: str = P1, rank: int = 1) -> RankedPassage:
    return RankedPassage(
        chunkId=chunk_id,
        parentId=parent_id,
        rank=rank,
        score=0.9,
        foundBy=["bm25"],
    )


def make_context(**overrides: Any) -> ContextRequested:
    values: dict[str, Any] = {
        "outcome": "results",
        "msgId": MSG_ID,
        "userId": USER_ID,
        "tenant": TENANT,
        "mode": "normal",
        "evaluation": False,
        "entitlements": make_entitlements(),
        "piiBlock": "OPAQUE-BLOCK",
        "provisionalTier": ProvisionalTier(
            tier="standard",
            reasons=["ENTITY_PRESENT"],
            confidence=0.9,
        ),
        "standaloneQuestion": "When is the supplier not liable for <Person_17>?",
        "passages": [_passage()],
        "search": _search(),
    }
    values.update(overrides)
    return ContextRequested.model_validate(values)


def make_insufficient(**overrides: Any) -> ContextRequested:
    values: dict[str, Any] = {
        "outcome": "insufficientContext",
        "msgId": MSG_ID,
        "userId": USER_ID,
        "tenant": TENANT,
        "mode": "normal",
        "evaluation": False,
        "entitlements": make_entitlements(),
        "piiBlock": "OPAQUE-BLOCK",
        "provisionalTier": ProvisionalTier(
            tier="low",
            reasons=["LOOKUP_INTENT"],
            confidence=0.82,
        ),
        "standaloneQuestion": None,
        "passages": None,
        "search": None,
        "reasonCode": "NO_PASSAGES",
    }
    values.update(overrides)
    return ContextRequested.model_validate(values)


def make_denied(**overrides: Any) -> ContextRequested:
    values: dict[str, Any] = {
        "outcome": "denied",
        "msgId": MSG_ID,
        "userId": USER_ID,
        "tenant": TENANT,
        "mode": "normal",
        "evaluation": False,
        "entitlements": make_entitlements(),
        "piiBlock": "OPAQUE-BLOCK",
        "provisionalTier": None,
        "standaloneQuestion": None,
        "passages": None,
        "search": None,
        "reasonCode": "INJECTION_BLOCKED",
        "hint": "Remove the instruction and ask again.",
    }
    values.update(overrides)
    return ContextRequested.model_validate(values)


def message(job: ContextRequested | None = None, *, bearer: str | None = "obo-token"):
    body = (job or make_context()).model_dump_json(by_alias=True)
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


def chunk(  # noqa: PLR0913 - one test chunk with every stored field
    chunk_id: str,
    *,
    parent_id: str | None = P1,
    tenant: str = TENANT,
    text: str = "The supplier shall not be liable for <Person_17>.",
    section_path: tuple[str, ...] = ("1 Introduction", "Liability"),
    page_start: int = 3,
    page_end: int = 3,
    acl_groups: tuple[str, ...] = ("/acme/geneva",),
    doc_class: str = "regulated",
) -> ChunkItem:
    return ChunkItem(
        chunk_id=chunk_id,
        parent_id=parent_id,
        tenant=tenant,
        text=text,
        section_path=section_path,
        page_start=page_start,
        page_end=page_end,
        acl_groups=acl_groups,
        doc_class=doc_class,
    )


class FakeChunks:
    def __init__(
        self,
        items: list[ChunkItem] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.items = {item.chunk_id: item for item in (items or [])}
        self.error = error
        self.calls: list[list[str]] = []

    async def get_many(self, chunk_ids: list[str]) -> dict[str, ChunkItem]:
        self.calls.append(list(chunk_ids))
        if self.error is not None:
            raise self.error
        return {chunk_id: self.items[chunk_id] for chunk_id in chunk_ids if chunk_id in self.items}


class FakePii:
    def __init__(
        self,
        values: dict[str, str] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.values = dict(values or {})
        self.error = error
        self.calls: list[tuple[str, list[str], str, list[str]]] = []

    async def resolve(
        self,
        tenant: str,
        keys: list[str],
        block: str,
        *,
        corpus_keys: list[str] | None = None,
    ) -> dict[str, str]:
        eligible = list(corpus_keys or [])
        self.calls.append((tenant, list(keys), block, eligible))
        if self.error is not None:
            raise self.error
        return {key: self.values[key] for key in keys if key in self.values and key in eligible}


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
    def __init__(self, value: str = "answer-token", *, error: Exception | None = None) -> None:
        self.token = value
        self.error = error
        self.calls: list[str] = []

    async def __call__(self, subject: str) -> str:
        self.calls.append(subject)
        if self.error is not None:
            raise self.error
        return self.token


class WordCounter:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, text: str) -> int:
        self.calls.append(text)
        return len(text.split())


@dataclass
class Harness:
    service: ContextBuilderService
    chunks: FakeChunks
    pii: FakePii
    audit: FakeAudit
    queue: FakeQueue
    verify: FakeVerify
    exchange: FakeExchange
    counter: WordCounter


def harness(  # noqa: PLR0913 - one test harness with every collaborator
    *,
    chunks: FakeChunks | None = None,
    pii: FakePii | None = None,
    audit: FakeAudit | None = None,
    queue: FakeQueue | None = None,
    verify: FakeVerify | None = None,
    exchange: FakeExchange | None = None,
    counter: WordCounter | None = None,
    total_budget: int = 6_000,
    private_tenant: bool = False,
) -> Harness:
    chunks = chunks or FakeChunks()
    pii = pii or FakePii()
    audit = audit or FakeAudit()
    queue = queue or FakeQueue()
    verify = verify or FakeVerify()
    exchange = exchange or FakeExchange()
    counter = counter or WordCounter()

    def unit_of_work() -> ContextBuilderUnitOfWork:
        return ContextBuilderUnitOfWork(audit, queue)  # type: ignore[arg-type]

    service = ContextBuilderService(
        chunks,  # type: ignore[arg-type]
        pii,  # type: ignore[arg-type]
        unit_of_work,
        verify,
        exchange,
        counter,
        total_budget=total_budget,
        private_tenant=private_tenant,
    )
    return Harness(
        service=service,
        chunks=chunks,
        pii=pii,
        audit=audit,
        queue=queue,
        verify=verify,
        exchange=exchange,
        counter=counter,
    )
