from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from rag.commons.auth import Claims
from rag.commons.messaging import IncomingMessage, OutgoingMessage
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import (
    Entitlements,
    GuardResult,
    PreparedQueryMessage,
    ProvisionalTier,
)
from rag.embedding_worker.repositories.model_adapter import EmbeddingBatch
from rag.retrieve_rerank.business.models import SearchHit
from rag.retrieve_rerank.business.service import RetrievalService
from rag.retrieve_rerank.repositories.llm import RewriteResult, RewriteUsage
from rag.retrieve_rerank.uow import RetrieveUnitOfWork

MSG_ID = "0192f3a4-5b6c-7d8e-9f00-112233445566"
USER_ID = "u-1042"
TENANT = "acme"
VECTOR = (0.1, 0.2, 0.3)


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
        "aud": ("rag-retrieve",),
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


def make_prepared(**overrides: Any) -> PreparedQueryMessage:
    values: dict[str, Any] = {
        "outcome": "prepared",
        "msgId": MSG_ID,
        "userId": USER_ID,
        "tenant": TENANT,
        "entitlements": make_entitlements(),
        "mode": "normal",
        "evaluation": False,
        "piiBlock": "OPAQUE-PII-BLOCK",
        "fileIds": [],
        "standaloneQuestion": "When is the supplier not liable?",
        "bm25Query": "supplier liable",
        "embeddingText": "When is the supplier not liable?",
        "entityIds": ["e-17"],
        "provisionalTier": ProvisionalTier(
            tier="standard",
            reasons=["ENTITY_PRESENT"],
            confidence=0.9,
        ),
        "guard": GuardResult(label="clean"),
    }
    values.update(overrides)
    return PreparedQueryMessage.model_validate(values)


def make_denied(**overrides: Any) -> PreparedQueryMessage:
    values: dict[str, Any] = {
        "outcome": "denied",
        "msgId": MSG_ID,
        "userId": USER_ID,
        "tenant": TENANT,
        "entitlements": make_entitlements(),
        "mode": "normal",
        "evaluation": False,
        "piiBlock": "OPAQUE-PII-BLOCK",
        "fileIds": [],
        "reasonCode": "INJECTION_BLOCKED",
        "hint": "Remove the instruction and ask again.",
    }
    values.update(overrides)
    return PreparedQueryMessage.model_validate(values)


def message(job: PreparedQueryMessage | None = None, *, bearer: str | None = "obo-token"):
    body = (job or make_prepared()).model_dump_json(by_alias=True)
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


def hit(  # noqa: PLR0913 - one fake hit with every search field
    chunk_id: str,
    parent_id: str,
    *,
    doc_class: str = "general",
    entity_ids: tuple[str, ...] = (),
    score: float = 1.0,
    text: str = "The supplier is not liable for indirect losses.",
) -> SearchHit:
    return SearchHit(
        chunk_id=chunk_id,
        parent_id=parent_id,
        doc_class=doc_class,
        entity_ids=entity_ids,
        score=score,
        text=text,
    )


class FakeSearch:
    def __init__(
        self,
        *,
        bm25_hits: list[SearchHit] | None = None,
        dense_hits: list[SearchHit] | None = None,
        bm25_error: Exception | None = None,
        dense_error: Exception | None = None,
    ) -> None:
        self.bm25_hits = list(bm25_hits or [])
        self.dense_hits = list(dense_hits or [])
        self.bm25_error = bm25_error
        self.dense_error = dense_error
        self.bm25_calls: list[dict[str, Any]] = []
        self.dense_calls: list[dict[str, Any]] = []

    async def bm25(self, **kwargs: Any) -> list[SearchHit]:
        self.bm25_calls.append(kwargs)
        if self.bm25_error is not None:
            raise self.bm25_error
        return list(self.bm25_hits)

    async def dense(self, **kwargs: Any) -> list[SearchHit]:
        self.dense_calls.append(kwargs)
        if self.dense_error is not None:
            raise self.dense_error
        return list(self.dense_hits)


class FakeRerank:
    def __init__(
        self,
        scores: list[float] | None = None,
        *,
        scores_by_call: list[list[float]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.scores = scores
        self.scores_by_call = list(scores_by_call or [])
        self.error = error
        self.calls: list[tuple[str, list[str]]] = []

    async def score(self, query: str, passages: list[str]) -> list[float]:
        self.calls.append((query, list(passages)))
        if self.error is not None:
            raise self.error
        if self.scores_by_call:
            return list(self.scores_by_call.pop(0))
        if self.scores is not None:
            return list(self.scores)
        return [max(0.0, 0.9 - index * 0.1) for index in range(len(passages))]


class FakeRewriter:
    def __init__(
        self,
        rewritten: str = "rewritten query",
        *,
        error: Exception | None = None,
        usage: RewriteUsage | None = None,
    ) -> None:
        self.rewritten = rewritten
        self.error = error
        self.usage = usage or RewriteUsage(7, 3, 0.0, True)
        self.calls: list[str] = []

    async def rewrite(self, question: str) -> RewriteResult:
        self.calls.append(question)
        if self.error is not None:
            raise self.error
        return RewriteResult(text=self.rewritten, usage=self.usage)


class FakeEmbedder:
    def __init__(
        self, vector: tuple[float, ...] = VECTOR, *, error: Exception | None = None
    ) -> None:
        self.vector = vector
        self.error = error
        self.texts: list[list[str]] = []

    async def embed(self, texts: list[str]) -> EmbeddingBatch:
        self.texts.append(list(texts))
        if self.error is not None:
            raise self.error
        return EmbeddingBatch(vectors=(self.vector,))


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
    def __init__(self, value: str = "context-token", *, error: Exception | None = None) -> None:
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
    service: RetrievalService
    search: FakeSearch
    embedder: FakeEmbedder
    audit: FakeAudit
    queue: FakeQueue
    verify: FakeVerify
    exchange: FakeExchange
    rerank: FakeRerank | None
    rewriter: FakeRewriter | None


def harness(  # noqa: PLR0913 - one test harness with every collaborator
    *,
    search: FakeSearch | None = None,
    embedder: FakeEmbedder | None = None,
    audit: FakeAudit | None = None,
    queue: FakeQueue | None = None,
    verify: FakeVerify | None = None,
    exchange: FakeExchange | None = None,
    rerank: FakeRerank | None = None,
    rewriter: FakeRewriter | None = None,
    top_n: int = 5,
    entity_boost: float = 0.01,
    dense_only: bool = False,
    rerank_timeout_ms: int = 2_000,
    min_top_score: float = 0.30,
    min_margin: float = 0.05,
) -> Harness:
    search = search or FakeSearch()
    embedder = embedder or FakeEmbedder()
    audit = audit or FakeAudit()
    queue = queue or FakeQueue()
    verify = verify or FakeVerify()
    exchange = exchange or FakeExchange()

    def unit_of_work() -> RetrieveUnitOfWork:
        return RetrieveUnitOfWork(audit, queue)  # type: ignore[arg-type]

    service = RetrievalService(
        search,  # type: ignore[arg-type]
        embedder,  # type: ignore[arg-type]
        unit_of_work,
        verify,
        exchange,
        top_n=top_n,
        entity_boost=entity_boost,
        dense_only=dense_only,
        rerank=rerank,  # type: ignore[arg-type]
        rewrite=rewriter,  # type: ignore[arg-type]
        rerank_timeout_ms=rerank_timeout_ms,
        min_top_score=min_top_score,
        min_margin=min_margin,
    )
    return Harness(
        service=service,
        search=search,
        embedder=embedder,
        audit=audit,
        queue=queue,
        verify=verify,
        exchange=exchange,
        rerank=rerank,
        rewriter=rewriter,
    )
