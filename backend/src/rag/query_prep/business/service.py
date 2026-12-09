"""Business logic: turn a redacted query into a prepared or denied query.

The service verifies the hop token and its identity match, applies the cheap
entitlement and limit checks, runs deterministic guard rules, resolves a
follow-up into a standalone question, assigns the provisional tier, and stages
one counts-only audit entry plus the outbound message in a unit of work.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from rag.commons.auth import Claims
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import (
    GuardResult,
    PreparedQueryMessage,
    ProvisionalTier,
    QueryMessage,
)
from rag.query_prep.business.followup import resolve_followup
from rag.query_prep.business.guard_rules import BLOCKED, GuardOutcome, apply_guard
from rag.query_prep.business.limits import (
    INJECTION_BLOCKED,
    Denial,
    check_complexity,
    check_entitlements,
    check_hard_limits,
    denial,
)
from rag.query_prep.business.risk_rules import (
    DEFAULT_THRESHOLD,
    Classifier,
    TierDecision,
    decide_tier,
    heuristic_classifier,
)
from rag.query_prep.business.search_text import bm25_text, embedding_text
from rag.query_prep.repositories.queue import RETRIEVE_QUEUE
from rag.query_prep.uow import QueryPrepUnitOfWork

logger = logging.getLogger(__name__)

AUDIT_STAGE = "query-preparation"

VerifyToken = Callable[[str], Awaitable[Claims]]
ExchangeToken = Callable[[str], Awaitable[str]]
UnitOfWorkFactory = Callable[[], QueryPrepUnitOfWork]


class QueryPreparationService:
    def __init__(
        self,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        exchange_token: ExchangeToken,
        *,
        classifier: Classifier = heuristic_classifier,
        threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._exchange_token = exchange_token
        self._classifier = classifier
        self._threshold = threshold

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(QueryMessage)
        token = message.bearer_token
        if token is None:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the message has no on-behalf-of token")
        await self._authenticate(job, token)
        unit_of_work = self._unit_of_work_factory()
        try:
            result, audit_reason = self._prepare(job)
            next_token = await self._exchange_token(token)
            logger.info(
                "query_prep msg_id=%s outcome=%s reason=%s tier=%s guard=%s",
                job.msgId,
                result.outcome,
                audit_reason or "-",
                result.provisionalTier.tier if result.provisionalTier is not None else "-",
                result.guard.label if result.guard is not None else "-",
            )
            unit_of_work.add_audit(_audit_entry(job, result, audit_reason))
            unit_of_work.add_message(
                OutgoingMessage(
                    queue=RETRIEVE_QUEUE,
                    body=result,
                    group_id=job.msgId,
                    dedup_id=job.msgId,
                    attributes=message_attributes(next_token),
                )
            )
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _authenticate(self, job: QueryMessage, token: str) -> None:
        claims = await self._verify_token(token)
        if claims.sub != job.userId or not claims.tenant or claims.tenant != job.tenant:
            raise PermanentError(
                ErrorCode.FORBIDDEN,
                "the on-behalf-of token does not match the message",
            )

    def _prepare(self, job: QueryMessage) -> tuple[PreparedQueryMessage, str | None]:
        blocked = check_entitlements(job) or check_hard_limits(job)
        if blocked is not None:
            return _denied(job, blocked), blocked.reason_code

        guard = apply_guard(job.question)
        if guard.label == BLOCKED:
            return _denied(job, denial(INJECTION_BLOCKED)), guard.reason_code

        complexity = check_complexity(guard.text)
        if complexity is not None:
            return _denied(job, complexity), complexity.reason_code

        standalone, follow_up = resolve_followup(guard.text, job.chatContext)
        tier = decide_tier(
            question=standalone,
            entity_count=len(job.entityIds),
            guard_label=guard.label,
            follow_up=follow_up,
            classifier=self._classifier,
            threshold=self._threshold,
        )
        return _prepared(job, standalone, guard, tier), guard.reason_code


def _prepared(
    job: QueryMessage,
    standalone: str,
    guard: GuardOutcome,
    tier: TierDecision,
) -> PreparedQueryMessage:
    try:
        return PreparedQueryMessage(
            outcome="prepared",
            msgId=job.msgId,
            userId=job.userId,
            tenant=job.tenant,
            entitlements=job.entitlements,
            mode=job.mode,
            evaluation=job.evaluation,
            piiBlock=job.piiBlock,
            fileIds=job.fileIds,
            standaloneQuestion=standalone,
            bm25Query=bm25_text(standalone),
            embeddingText=embedding_text(standalone),
            entityIds=list(job.entityIds),
            provisionalTier=ProvisionalTier(
                tier=tier.tier,
                reasons=list(tier.reasons),
                confidence=tier.confidence,
            ),
            guard=GuardResult(label=guard.label, reasonCode=guard.reason_code),
        )
    except ValueError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the prepared query is invalid",
            cause=exc,
        ) from exc


def _denied(job: QueryMessage, refusal: Denial) -> PreparedQueryMessage:
    return PreparedQueryMessage(
        outcome="denied",
        msgId=job.msgId,
        userId=job.userId,
        tenant=job.tenant,
        entitlements=job.entitlements,
        mode=job.mode,
        evaluation=job.evaluation,
        piiBlock=job.piiBlock,
        fileIds=job.fileIds,
        reasonCode=refusal.reason_code,
        hint=refusal.hint,
    )


def _audit_entry(
    job: QueryMessage,
    result: PreparedQueryMessage,
    reason: str | None,
) -> AuditEntry:
    counts: dict[str, int] = {
        "chatTurns": len(job.chatContext),
        "entityIds": len(job.entityIds),
        "prepared": 1 if result.outcome == "prepared" else 0,
    }
    if result.guard is not None and result.guard.label != "clean":
        counts["guardFlag"] = 1
    if result.provisionalTier is not None and result.provisionalTier.tier == "low":
        counts["lowTier"] = 1
    return AuditEntry(
        tenant=job.tenant,
        stage=AUDIT_STAGE,
        outcome="ok" if result.outcome == "prepared" else "denied",
        msg_id=job.msgId,
        actor_id=job.userId,
        reason_code=reason,
        counts=counts,
    )


__all__ = ["QueryPreparationService"]
