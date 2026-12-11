"""Business logic: hybrid retrieval, fusion, and passage selection.

The service verifies the hop token, passes a denied preparation result straight
through, fails closed on empty entitlements, embeds the query, runs BM25 and
dense k-NN in parallel with identical filters, fuses the ranks with the entity
boost, keeps the best chunk per parent, and cuts at ``RETRIEVE_TOP_N``. There
is no reranker or rewrite in C5, so ``search.rerank`` is ``none``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from rag.commons.auth import Claims
from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import (
    ContextRequested,
    PreparedQueryMessage,
    ProvisionalTier,
    RankedPassage,
    SearchInfo,
)
from rag.embedding_worker.repositories.model_adapter import ModelAdapter
from rag.retrieve_rerank.business.filters import allowed_classes, build_filters
from rag.retrieve_rerank.business.fusion import dense_only, fuse
from rag.retrieve_rerank.business.models import FusedHit, SearchHit
from rag.retrieve_rerank.business.selection import CANDIDATE_LIMIT, select
from rag.retrieve_rerank.repositories.queue import CONTEXT_BUILDER_QUEUE
from rag.retrieve_rerank.repositories.search import ChunkSearchRepository
from rag.retrieve_rerank.uow import RetrieveUnitOfWork

logger = logging.getLogger(__name__)

AUDIT_STAGE = "retrieval"
INSUFFICIENT_CONTEXT = "NO_PASSAGES"
DEFAULT_TOP_N = 5
DEFAULT_ENTITY_BOOST = 0.01
RETRIEVER_COUNT = 2
MARGIN_REFERENCE_INDEX = 4

VerifyToken = Callable[[str], Awaitable[Claims]]
ExchangeToken = Callable[[str], Awaitable[str]]
UnitOfWorkFactory = Callable[[], RetrieveUnitOfWork]
AuditOutcome = Literal["ok", "denied", "skipped"]


@dataclass(frozen=True, slots=True)
class _Outcome:
    result: ContextRequested
    counts: dict[str, int]
    reason: str | None
    audit_outcome: AuditOutcome


class RetrievalService:
    def __init__(  # noqa: PLR0913 - one worker's explicit dependencies
        self,
        search: ChunkSearchRepository,
        embedder: ModelAdapter,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        exchange_token: ExchangeToken,
        *,
        top_n: int = DEFAULT_TOP_N,
        entity_boost: float = DEFAULT_ENTITY_BOOST,
        dense_only: bool = False,
    ) -> None:
        self._search = search
        self._embedder = embedder
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._exchange_token = exchange_token
        self._top_n = top_n
        self._entity_boost = entity_boost
        self._dense_only = dense_only

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(PreparedQueryMessage)
        token = message.bearer_token
        if token is None:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the message has no on-behalf-of token")
        await self._authenticate(job, token)
        unit_of_work = self._unit_of_work_factory()
        try:
            outcome = await self._retrieve(job)
            next_token = await self._exchange_token(token)
            logger.info(
                "retrieve msg_id=%s outcome=%s reason=%s passages=%d mode=%s",
                job.msgId,
                outcome.result.outcome,
                outcome.reason or "-",
                outcome.counts.get("passages", 0),
                "denseOnly" if self._dense_only else "hybrid",
            )
            unit_of_work.add_audit(_audit_entry(job, outcome))
            unit_of_work.add_message(
                OutgoingMessage(
                    queue=CONTEXT_BUILDER_QUEUE,
                    body=outcome.result,
                    group_id=job.msgId,
                    dedup_id=job.msgId,
                    attributes=message_attributes(next_token),
                )
            )
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _authenticate(self, job: PreparedQueryMessage, token: str) -> None:
        claims = await self._verify_token(token)
        if claims.sub != job.userId or not claims.tenant or claims.tenant != job.tenant:
            raise PermanentError(
                ErrorCode.FORBIDDEN,
                "the on-behalf-of token does not match the message",
            )

    async def _retrieve(self, job: PreparedQueryMessage) -> _Outcome:
        if job.outcome == "denied":
            if not job.reasonCode:
                raise PermanentError(
                    ErrorCode.VALIDATION_FAILED,
                    "a denied preparation result has no reason code",
                )
            return _Outcome(
                result=_context(
                    job,
                    outcome="denied",
                    provisional_tier=None,
                    standalone_question=None,
                    reason_code=job.reasonCode,
                    hint=job.hint,
                ),
                counts=_zero_counts(),
                reason=job.reasonCode,
                audit_outcome="denied",
            )
        if job.bm25Query is None or job.embeddingText is None or job.standaloneQuestion is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a prepared result has no search text",
            )

        filters = build_filters(job)
        vector = await self._embed(job.embeddingText)
        if self._dense_only:
            bm25_hits: list[SearchHit] = []
            dense_hits = await self._search.dense(
                vector=vector,
                filters=filters,
                size=CANDIDATE_LIMIT,
            )
            degraded: list[str] = []
        else:
            bm25_result, dense_result = await asyncio.gather(
                self._search.bm25(
                    query=job.bm25Query,
                    filters=filters,
                    size=CANDIDATE_LIMIT,
                ),
                self._search.dense(
                    vector=vector,
                    filters=filters,
                    size=CANDIDATE_LIMIT,
                ),
                return_exceptions=True,
            )
            bm25_hits, dense_hits, degraded = _collect_hits(bm25_result, dense_result)

        allowed = allowed_classes(job)
        bm25_hits = [hit for hit in bm25_hits if hit.doc_class in allowed]
        dense_hits = [hit for hit in dense_hits if hit.doc_class in allowed]
        if self._dense_only:
            fused = dense_only(dense_hits)
        else:
            fused = fuse(
                bm25_hits,
                dense_hits,
                query_entity_ids=job.entityIds or [],
                entity_boost=self._entity_boost,
            )
        selected = select(fused, top_n=self._top_n)
        counts = {
            "bm25Hits": len(bm25_hits),
            "denseHits": len(dense_hits),
            "candidates": len(fused),
            "passages": len(selected),
        }
        if not selected:
            return _Outcome(
                result=_context(
                    job,
                    outcome="insufficientContext",
                    provisional_tier=job.provisionalTier,
                    standalone_question=None,
                    reason_code=INSUFFICIENT_CONTEXT,
                ),
                counts=counts,
                reason=INSUFFICIENT_CONTEXT,
                audit_outcome="skipped",
            )
        degraded_flags: list[Literal["RERANK_FALLBACK", "RERANK_DOWN", "ONE_RETRIEVER"]] = (
            ["ONE_RETRIEVER"] if degraded else []
        )
        result = _context(
            job,
            outcome="results",
            provisional_tier=job.provisionalTier,
            standalone_question=job.standaloneQuestion,
            passages=_passages(selected),
            search=SearchInfo(
                filters=filters,
                rerank="none",
                rewritten=False,
                top1=selected[0].score,
                margin=_margin(selected),
                degraded=degraded_flags,
            ),
        )
        return _Outcome(result=result, counts=counts, reason=None, audit_outcome="ok")

    async def _embed(self, text: str) -> tuple[float, ...]:
        batch = await self._embedder.embed([text])
        if len(batch.vectors) != 1:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the embedding model returned an inconsistent result",
            )
        return batch.vectors[0]


def _collect_hits(
    bm25_result: object,
    dense_result: object,
) -> tuple[list[SearchHit], list[SearchHit], list[str]]:
    failures = [
        result for result in (bm25_result, dense_result) if isinstance(result, BaseException)
    ]
    if len(failures) == RETRIEVER_COUNT:
        for failure in failures:
            if not _is_degradable(failure):
                raise failure
        raise failures[0]
    if failures and not _is_degradable(failures[0]):
        raise failures[0]
    return (
        _as_hits(bm25_result),
        _as_hits(dense_result),
        ["ONE_RETRIEVER"] if failures else [],
    )


def _as_hits(value: object) -> list[SearchHit]:
    if isinstance(value, list):
        return [hit for hit in value if isinstance(hit, SearchHit)]
    return []


def _is_degradable(exc: BaseException) -> bool:
    return isinstance(exc, AppError) and exc.is_transient


def _passages(selected: Sequence[FusedHit]) -> list[RankedPassage]:
    try:
        return [
            RankedPassage(
                chunkId=hit.chunk_id,
                parentId=hit.parent_id,
                rank=rank,
                score=hit.score,
                foundBy=list(hit.found_by),
            )
            for rank, hit in enumerate(selected, start=1)
        ]
    except ValueError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "a ranked passage is invalid",
            cause=exc,
        ) from exc


def _margin(selected: Sequence[FusedHit]) -> float:
    if len(selected) < RETRIEVER_COUNT:
        return 0.0
    reference = (
        selected[MARGIN_REFERENCE_INDEX].score
        if len(selected) > MARGIN_REFERENCE_INDEX
        else selected[-1].score
    )
    return max(0.0, selected[0].score - reference)


def _context(  # noqa: PLR0913 - one output message's explicit fields
    job: PreparedQueryMessage,
    *,
    outcome: Literal["results", "insufficientContext", "denied"],
    provisional_tier: ProvisionalTier | None,
    standalone_question: str | None,
    passages: list[RankedPassage] | None = None,
    search: SearchInfo | None = None,
    reason_code: str | None = None,
    hint: str | None = None,
) -> ContextRequested:
    return ContextRequested(
        outcome=outcome,
        msgId=job.msgId,
        userId=job.userId,
        tenant=job.tenant,
        mode=job.mode,
        evaluation=job.evaluation,
        entitlements=job.entitlements,
        piiBlock=job.piiBlock,
        provisionalTier=provisional_tier,
        standaloneQuestion=standalone_question,
        passages=passages,
        search=search,
        reasonCode=reason_code,
        hint=hint,
    )


def _zero_counts() -> dict[str, int]:
    return {"bm25Hits": 0, "denseHits": 0, "candidates": 0, "passages": 0}


def _audit_entry(job: PreparedQueryMessage, outcome: _Outcome) -> AuditEntry:
    return AuditEntry(
        tenant=job.tenant,
        stage=AUDIT_STAGE,
        outcome=outcome.audit_outcome,
        msg_id=job.msgId,
        actor_id=job.userId,
        reason_code=outcome.reason,
        counts=dict(outcome.counts),
    )


__all__ = ["RetrievalService"]
