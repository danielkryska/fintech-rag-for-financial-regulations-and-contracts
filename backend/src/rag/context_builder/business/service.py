"""Business logic: build the numbered answer prompt and resolve PII values.

The service verifies the hop token, maps denied/insufficient outcomes straight
through, fetches the child chunks and parent sections, re-checks entitlement on
every chunk, enforces the prompt token budget, numbers the passages, collects
the only allowed placeholder keys, and resolves them for the entitled caller.
The resolved map never enters the prompt; the answer worker applies the
``<passages>`` envelope and the data-not-instructions rule from the structured
prompt and the system budget.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from rag.commons.auth import Claims
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry
from rag.context_builder.business.allowed_keys import collect_keys
from rag.context_builder.business.citation_map import build_citation_map
from rag.context_builder.business.models import PassageCandidate
from rag.context_builder.business.passage_assembly import assemble
from rag.context_builder.business.prompt import SYSTEM_INSTRUCTIONS
from rag.context_builder.business.tier import (
    DEFAULT_MIN_MARGIN,
    DEFAULT_MIN_TOP_SCORE,
    EVIDENCE_VERSION,
    RiskTier,
    evidence_tier,
    risk_tier,
)
from rag.context_builder.business.token_budget import TokenCounter, fit_passages
from rag.context_builder.repositories.chunks import ContextChunkRepository
from rag.context_builder.repositories.pii_registry import PiiRegistryRepository
from rag.context_builder.repositories.queue import ANSWER_QUEUE
from rag.context_builder.uow import ContextBuilderUnitOfWork
from rag.contracts.dtos import (
    AnswerPrompt,
    AnswerRequested,
    ContextRequested,
    PromptPassage,
)

logger = logging.getLogger(__name__)

AUDIT_STAGE = "context"
INSUFFICIENT_CONTEXT = "NO_PASSAGES"
BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
DEFAULT_TOTAL_BUDGET = 6_000
MAX_ALLOWED_KEYS = 64

VerifyToken = Callable[[str], Awaitable[Claims]]
ExchangeToken = Callable[[str], Awaitable[str]]
UnitOfWorkFactory = Callable[[], ContextBuilderUnitOfWork]
AuditOutcome = Literal["ok", "denied", "skipped"]


@dataclass(frozen=True, slots=True)
class _Outcome:
    result: AnswerRequested
    counts: dict[str, int]
    reason: str | None
    reasons: tuple[str, ...]
    audit_outcome: AuditOutcome


class ContextBuilderService:
    def __init__(  # noqa: PLR0913, PLR0917 - one worker's explicit dependencies
        self,
        chunks: ContextChunkRepository,
        pii: PiiRegistryRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        exchange_token: ExchangeToken,
        count_tokens: TokenCounter,
        *,
        total_budget: int = DEFAULT_TOTAL_BUDGET,
        private_tenant: bool = False,
        min_top_score: float = DEFAULT_MIN_TOP_SCORE,
        min_margin: float = DEFAULT_MIN_MARGIN,
    ) -> None:
        self._chunks = chunks
        self._pii = pii
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._exchange_token = exchange_token
        self._count_tokens = count_tokens
        self._total_budget = total_budget
        self._private_tenant = private_tenant
        self._min_top_score = min_top_score
        self._min_margin = min_margin

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(ContextRequested)
        token = message.bearer_token
        if token is None:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the message has no on-behalf-of token")
        await self._authenticate(job, token)
        unit_of_work = self._unit_of_work_factory()
        try:
            outcome = await self._build(job)
            next_token = await self._exchange_token(token)
            logger.info(
                "context_builder msg_id=%s outcome=%s risk=%s reason=%s "
                "passages_in=%d passages_used=%d keys_resolved=%d keys_missing=%d",
                job.msgId,
                outcome.result.outcome,
                outcome.result.riskTier,
                outcome.reason or "-",
                outcome.counts.get("passagesIn", 0),
                outcome.counts.get("passagesUsed", 0),
                outcome.counts.get("keysResolved", 0),
                outcome.counts.get("keysMissing", 0),
            )
            unit_of_work.add_audit(_audit_entry(job, outcome))
            unit_of_work.add_message(
                OutgoingMessage(
                    queue=ANSWER_QUEUE,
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

    async def _authenticate(self, job: ContextRequested, token: str) -> None:
        claims = await self._verify_token(token)
        if claims.sub != job.userId or not claims.tenant or claims.tenant != job.tenant:
            raise PermanentError(
                ErrorCode.FORBIDDEN,
                "the on-behalf-of token does not match the message",
            )

    async def _build(self, job: ContextRequested) -> _Outcome:
        risk = risk_tier(job.provisionalTier)
        if job.outcome == "denied":
            reason = _require_reason(job)
            reasons = _reason_codes(job, (reason,))
            return _Outcome(
                result=self._answer(
                    job,
                    outcome="denied",
                    risk=risk,
                    reasons=reasons,
                    reason_code=reason,
                    hint=job.hint,
                ),
                counts=_zero_counts(risk),
                reason=reason,
                reasons=reasons,
                audit_outcome="denied",
            )
        if job.outcome == "insufficientContext":
            reason = _require_reason(job)
            reasons = _reason_codes(job, (reason,))
            return _Outcome(
                result=self._answer(
                    job,
                    outcome="insufficientContext",
                    risk=risk,
                    reasons=reasons,
                    reason_code=reason,
                    hint=job.hint,
                ),
                counts=_zero_counts(risk),
                reason=reason,
                reasons=reasons,
                audit_outcome="skipped",
            )
        return await self._build_ready(job, risk)

    async def _build_ready(self, job: ContextRequested, risk: RiskTier) -> _Outcome:
        if job.standaloneQuestion is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a results outcome has no standalone question",
            )
        passages = job.passages
        if not passages:
            return self._insufficient(job, risk, INSUFFICIENT_CONTEXT, 0)
        if not job.entitlements.groups:
            raise PermanentError(ErrorCode.ENTITLEMENT_MISSING, "the caller has no ACL groups")

        chunk_ids = [passage.chunkId for passage in passages]
        parent_ids = [passage.parentId for passage in passages]
        items = await self._chunks.get_many([*chunk_ids, *parent_ids])
        candidates, _ = assemble(
            passages,
            items,
            tenant=job.tenant,
            acl_groups=frozenset(job.entitlements.groups),
        )
        if not candidates:
            return self._insufficient(job, risk, INSUFFICIENT_CONTEXT, len(passages))

        budget = fit_passages(
            job.standaloneQuestion,
            candidates,
            count_tokens=self._count_tokens,
            total_budget=self._total_budget,
        )
        if not budget.passages:
            return self._insufficient(job, risk, BUDGET_EXCEEDED, len(passages))

        final = evidence_tier(
            job.provisionalTier,
            budget.passages,
            job.search,
            min_top_score=self._min_top_score,
            min_margin=self._min_margin,
        )
        prompt_passages = _prompt_passages(budget.passages)
        keys = collect_keys(job.standaloneQuestion, prompt_passages)
        corpus_keys = collect_keys("", prompt_passages)
        if len(keys) > MAX_ALLOWED_KEYS:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the prompt has too many placeholder keys",
            )
        values = await self._pii.resolve(
            job.tenant,
            keys,
            job.piiBlock,
            corpus_keys=corpus_keys,
        )
        reasons = _reason_codes(job, final.reasons)
        result = self._answer(
            job,
            outcome="ready",
            risk=final.tier,
            reasons=reasons,
            prompt=AnswerPrompt(
                system=SYSTEM_INSTRUCTIONS,
                question=job.standaloneQuestion,
                passages=prompt_passages,
                allowedKeys=keys,
            ),
            citation_map=build_citation_map(prompt_passages),
            pii_block=values,
        )
        counts = {
            "passagesIn": len(passages),
            "passagesUsed": len(prompt_passages),
            "passagesDropped": len(passages) - len(prompt_passages),
            "questionTokens": budget.question_tokens,
            "passageTokens": budget.passage_tokens,
            "keysResolved": len(values),
            "keysMissing": len(keys) - len(values),
            "lowTier": 1 if final.tier == "low" else 0,
            "tierPromoted": 1 if final.promoted else 0,
        }
        return _Outcome(
            result=result,
            counts=counts,
            reason=None,
            reasons=reasons,
            audit_outcome="ok",
        )

    def _insufficient(
        self,
        job: ContextRequested,
        risk: RiskTier,
        reason: str,
        passages_in: int,
    ) -> _Outcome:
        counts = _zero_counts(risk)
        counts["passagesIn"] = passages_in
        reasons = _reason_codes(job, (reason,))
        return _Outcome(
            result=self._answer(
                job,
                outcome="insufficientContext",
                risk=risk,
                reasons=reasons,
                reason_code=reason,
            ),
            counts=counts,
            reason=reason,
            reasons=reasons,
            audit_outcome="skipped",
        )

    def _answer(  # noqa: PLR0913 - one output message's explicit fields
        self,
        job: ContextRequested,
        *,
        outcome: Literal["ready", "insufficientContext", "denied"],
        risk: RiskTier,
        reasons: tuple[str, ...],
        prompt: AnswerPrompt | None = None,
        citation_map: dict[str, str] | None = None,
        pii_block: dict[str, str] | None = None,
        reason_code: str | None = None,
        hint: str | None = None,
    ) -> AnswerRequested:
        return AnswerRequested(
            outcome=outcome,
            msgId=job.msgId,
            userId=job.userId,
            tenant=job.tenant,
            mode=job.mode,
            evaluation=job.evaluation,
            riskTier=risk,
            riskReasons=list(reasons),
            classifierVersion=job.provisionalTier.classifierVersion
            if job.provisionalTier is not None
            else None,
            evidenceVersion=EVIDENCE_VERSION,
            privateTenant=self._private_tenant,
            prompt=prompt,
            citationMap=citation_map,
            piiBlock=pii_block,
            reasonCode=reason_code,
            hint=hint,
        )


def _require_reason(job: ContextRequested) -> str:
    if not job.reasonCode:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "a non-results outcome has no reason code",
        )
    return job.reasonCode


def _prompt_passages(candidates: Sequence[PassageCandidate]) -> list[PromptPassage]:
    try:
        return [
            PromptPassage(
                n=index,
                chunkId=candidate.chunk_id,
                title=candidate.title,
                pageStart=candidate.page_start,
                pageEnd=candidate.page_end,
                text=candidate.text,
            )
            for index, candidate in enumerate(candidates, start=1)
        ]
    except ValueError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "a prompt passage is invalid",
            cause=exc,
        ) from exc


def _zero_counts(risk: RiskTier) -> dict[str, int]:
    return {
        "passagesIn": 0,
        "passagesUsed": 0,
        "passagesDropped": 0,
        "questionTokens": 0,
        "passageTokens": 0,
        "keysResolved": 0,
        "keysMissing": 0,
        "lowTier": 1 if risk == "low" else 0,
    }


def _reason_codes(job: ContextRequested, extra: tuple[str, ...]) -> tuple[str, ...]:
    codes: list[str] = []
    if job.provisionalTier is not None:
        codes.extend(job.provisionalTier.reasons)
    for code in extra:
        if code not in codes:
            codes.append(code)
    return tuple(codes)


def _audit_entry(job: ContextRequested, outcome: _Outcome) -> AuditEntry:
    versions = {"evidence": EVIDENCE_VERSION}
    risk_version: str | None = None
    if job.provisionalTier is not None and job.provisionalTier.classifierVersion:
        risk_version = job.provisionalTier.classifierVersion
        versions["risk"] = risk_version
    return AuditEntry(
        tenant=job.tenant,
        stage=AUDIT_STAGE,
        outcome=outcome.audit_outcome,
        msg_id=job.msgId,
        actor_id=job.userId,
        reason_code=outcome.reason,
        reason_codes=list(outcome.reasons),
        classifier_version=risk_version,
        classifier_versions=versions,
        counts=dict(outcome.counts),
    )


__all__ = ["ContextBuilderService"]
