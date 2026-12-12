"""Business logic: hybrid retrieval, fusion, and passage selection.

The service verifies the hop token, passes a denied preparation result straight
through, fails closed on empty entitlements, embeds the query, runs BM25 and
dense k-NN in parallel with identical filters, fuses the ranks with the entity
boost, reranks the top 20, keeps the best chunk per parent, and cuts at
``RETRIEVE_TOP_N``. A reranker timeout or outage keeps the fused order; a
threshold miss triggers one query rewrite and then the insufficient-context
fallback.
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
from rag.commons.model_adapter import ModelAdapter
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import (
    ContextRequested,
    PreparedQueryMessage,
    ProvisionalTier,
    RankedPassage,
    SearchFilters,
    SearchInfo,
)
from rag.retrieve_rerank.business.filters import allowed_classes, build_filters
from rag.retrieve_rerank.business.fusion import dense_only, fuse
from rag.retrieve_rerank.business.models import FusedHit, SearchHit
from rag.retrieve_rerank.business.selection import CANDIDATE_LIMIT, select
from rag.retrieve_rerank.business.thresholds import (
    RerankState,
    clears_thresholds,
    top1_and_margin,
    with_rerank_scores,
)
from rag.retrieve_rerank.repositories.llm import QueryRewriter, RewriteResult, RewriteUsage
from rag.retrieve_rerank.repositories.queue import CONTEXT_BUILDER_QUEUE
from rag.retrieve_rerank.repositories.rerank import RerankRepository
from rag.retrieve_rerank.repositories.search import ChunkSearchRepository
from rag.retrieve_rerank.uow import RetrieveUnitOfWork

logger = logging.getLogger(__name__)

AUDIT_STAGE = "retrieval"
INSUFFICIENT_CONTEXT = "NO_PASSAGES"
LOW_SCORE = "LOW_SCORE"
DEFAULT_TOP_N = 5
DEFAULT_ENTITY_BOOST = 0.01
DEFAULT_RERANK_TIMEOUT_MS = 2_000
DEFAULT_MIN_TOP_SCORE = 0.30
DEFAULT_MIN_MARGIN = 0.05
RETRIEVER_COUNT = 2

Degradation = Literal["RERANK_FALLBACK", "RERANK_DOWN", "ONE_RETRIEVER"]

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


@dataclass(frozen=True, slots=True)
class _SearchResult:
    selected: list[FusedHit]
    candidates: int
    rerank_state: RerankState
    degraded: list[Degradation]
    bm25_hits: int
    dense_hits: int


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
        rerank: RerankRepository | None = None,
        rewrite: QueryRewriter | None = None,
        rerank_timeout_ms: int = DEFAULT_RERANK_TIMEOUT_MS,
        min_top_score: float = DEFAULT_MIN_TOP_SCORE,
        min_margin: float = DEFAULT_MIN_MARGIN,
    ) -> None:
        self._search = search
        self._embedder = embedder
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._exchange_token = exchange_token
        self._top_n = top_n
        self._entity_boost = entity_boost
        self._dense_only = dense_only
        self._rerank = rerank
        self._rewrite = rewrite
        self._rerank_timeout_ms = rerank_timeout_ms
        self._min_top_score = min_top_score
        self._min_margin = min_margin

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
        result = await self._run_once(
            job,
            filters,
            bm25_query=job.bm25Query,
            embedding_text=job.embeddingText,
            rerank_query=job.standaloneQuestion,
            dense_only_mode=self._dense_only,
        )
        rewritten = False
        rewrite_usage: RewriteUsage | None = None
        if self._below_thresholds(result):
            rewrite_result = await self._rewrite_query(job.standaloneQuestion)
            if rewrite_result is not None:
                rewritten = True
                rewrite_usage = rewrite_result.usage
                result = await self._run_once(
                    job,
                    filters,
                    bm25_query=rewrite_result.text,
                    embedding_text=rewrite_result.text,
                    rerank_query=rewrite_result.text,
                    dense_only_mode=False,
                )
        counts = {
            "bm25Hits": result.bm25_hits,
            "denseHits": result.dense_hits,
            "candidates": result.candidates,
            "passages": len(result.selected),
            "rerankApplied": 1 if result.rerank_state == "applied" else 0,
            "rerankFallback": 1 if result.rerank_state == "fallback" else 0,
        }
        if rewrite_usage is not None:
            counts.update(rewrite_usage.counts())
        if not result.selected:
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
        top1, margin = top1_and_margin(result.selected)
        if result.rerank_state == "applied" and not clears_thresholds(
            top1,
            margin,
            min_top_score=self._min_top_score,
            min_margin=self._min_margin,
        ):
            return _Outcome(
                result=_context(
                    job,
                    outcome="insufficientContext",
                    provisional_tier=job.provisionalTier,
                    standalone_question=None,
                    reason_code=LOW_SCORE,
                ),
                counts=counts,
                reason=LOW_SCORE,
                audit_outcome="skipped",
            )
        result_message = _context(
            job,
            outcome="results",
            provisional_tier=job.provisionalTier,
            standalone_question=job.standaloneQuestion,
            passages=_passages(result.selected),
            search=SearchInfo(
                filters=filters,
                rerank=result.rerank_state,
                rewritten=rewritten,
                top1=top1,
                margin=margin,
                degraded=result.degraded,
            ),
        )
        return _Outcome(
            result=result_message,
            counts=counts,
            reason=None,
            audit_outcome="ok",
        )

    async def _run_once(  # noqa: PLR0913 - one search pass's explicit inputs
        self,
        job: PreparedQueryMessage,
        filters: SearchFilters,
        *,
        bm25_query: str,
        embedding_text: str,
        rerank_query: str,
        dense_only_mode: bool,
    ) -> _SearchResult:
        vector = await self._embed(embedding_text)
        if dense_only_mode:
            bm25_hits: list[SearchHit] = []
            dense_hits = await self._search.dense(
                vector=vector,
                filters=filters,
                size=CANDIDATE_LIMIT,
            )
            degraded: list[Degradation] = []
        else:
            bm25_result, dense_result = await asyncio.gather(
                self._search.bm25(
                    query=bm25_query,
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
        if dense_only_mode:
            fused = dense_only(dense_hits)
            rerank_state: RerankState = "none"
        else:
            fused = fuse(
                bm25_hits,
                dense_hits,
                query_entity_ids=job.entityIds or [],
                entity_boost=self._entity_boost,
            )
            fused, rerank_state, rerank_degraded = await self._rerank_candidates(
                rerank_query,
                fused,
            )
            degraded = [*degraded, *rerank_degraded]
        return _SearchResult(
            selected=select(fused, top_n=self._top_n),
            candidates=len(fused),
            rerank_state=rerank_state,
            degraded=degraded,
            bm25_hits=len(bm25_hits),
            dense_hits=len(dense_hits),
        )

    def _below_thresholds(self, result: _SearchResult) -> bool:
        if result.rerank_state != "applied":
            return False
        top1, margin = top1_and_margin(result.selected)
        return not clears_thresholds(
            top1,
            margin,
            min_top_score=self._min_top_score,
            min_margin=self._min_margin,
        )

    async def _rerank_candidates(
        self,
        query: str,
        fused: Sequence[FusedHit],
    ) -> tuple[list[FusedHit], RerankState, list[Degradation]]:
        if self._rerank is None:
            return list(fused), "none", []
        candidates = fused[:CANDIDATE_LIMIT]
        try:
            scores = await asyncio.wait_for(
                self._rerank.score(query, [hit.text for hit in candidates]),
                timeout=self._rerank_timeout_ms / 1000.0,
            )
        except TimeoutError:
            logger.info("retrieve rerank fallback reason=TIMEOUT")
            return list(fused), "fallback", ["RERANK_FALLBACK"]
        except AppError as exc:
            logger.info("retrieve rerank fallback code=%s", exc.code)
            return list(fused), "fallback", ["RERANK_FALLBACK"]
        return with_rerank_scores(candidates, scores), "applied", []

    async def _rewrite_query(self, question: str) -> RewriteResult | None:
        if self._rewrite is None:
            return None
        try:
            result = await self._rewrite.rewrite(question)
        except AppError as exc:
            logger.info("retrieve rewrite skipped code=%s", exc.code)
            return None
        text = result.text.strip()[:2_000]
        if not text:
            return None
        return RewriteResult(text=text, usage=result.usage)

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
) -> tuple[list[SearchHit], list[SearchHit], list[Degradation]]:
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
    return {
        "bm25Hits": 0,
        "denseHits": 0,
        "candidates": 0,
        "passages": 0,
        "rerankApplied": 0,
        "rerankFallback": 0,
    }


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
