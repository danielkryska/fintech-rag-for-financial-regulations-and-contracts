"""Business logic: turn a redacted query into a prepared or denied query.

The service verifies the hop token and its identity match, applies the cheap
entitlement and limit checks, runs deterministic guard rules, resolves a
follow-up into a standalone question, expands glossary acronyms for the two
retrieval texts, assigns the provisional tier, and stages one counts-only audit
entry plus the outbound message in a unit of work.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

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
from rag.query_prep.business.glossary import (
    GlossaryLoader,
    GlossarySnapshot,
    acronym_candidates,
)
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
    CLASSIFIER_VERSION,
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


@dataclass(frozen=True, slots=True)
class _Prepared:
    message: PreparedQueryMessage
    reason: str | None
    glossary_expansions: int


class QueryPreparationService:
    def __init__(  # noqa: PLR0913 - one composition root with every collaborator
        self,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        exchange_token: ExchangeToken,
        *,
        load_glossary: GlossaryLoader,
        classifier: Classifier = heuristic_classifier,
        threshold: float = DEFAULT_THRESHOLD,
        classifier_version: str = CLASSIFIER_VERSION,
    ) -> None:
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._exchange_token = exchange_token
        self._load_glossary = load_glossary
        self._classifier = classifier
        self._threshold = threshold
        self._classifier_version = classifier_version

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(QueryMessage)
        token = message.bearer_token
        if token is None:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the message has no on-behalf-of token")
        await self._authenticate(job, token)
        unit_of_work = self._unit_of_work_factory()
        try:
            prepared = await self._prepare(job)
            result = prepared.message
            next_token = await self._exchange_token(token)
            logger.info(
                "query_prep msg_id=%s outcome=%s reason=%s tier=%s guard=%s glossary=%d",
                job.msgId,
                result.outcome,
                prepared.reason or "-",
                result.provisionalTier.tier if result.provisionalTier is not None else "-",
                result.guard.label if result.guard is not None else "-",
                prepared.glossary_expansions,
            )
            unit_of_work.add_audit(
                _audit_entry(
                    job,
                    result,
                    prepared.reason,
                    prepared.glossary_expansions,
                    self._classifier_version,
                )
            )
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

    async def _prepare(self, job: QueryMessage) -> _Prepared:
        blocked = check_entitlements(job) or check_hard_limits(job)
        if blocked is not None:
            return _denied_prepared(job, blocked)

        guard = apply_guard(job.question)
        if guard.label == BLOCKED:
            return _denied_prepared(job, denial(INJECTION_BLOCKED), guard.reason_code)

        complexity = check_complexity(guard.text)
        if complexity is not None:
            return _denied_prepared(job, complexity)

        standalone, follow_up = resolve_followup(guard.text, job.chatContext)
        snapshot = await self._load_glossary(acronym_candidates(standalone))
        await self._prepare_classifier()
        tier = decide_tier(
            question=standalone,
            entity_count=len(job.entityIds),
            guard_label=guard.label,
            follow_up=follow_up,
            classifier=self._classifier,
            threshold=self._threshold,
        )
        return _Prepared(
            message=_prepared(job, standalone, guard, tier, snapshot, self._classifier_version),
            reason=guard.reason_code,
            glossary_expansions=snapshot.expanded,
        )

    async def _prepare_classifier(self) -> None:
        prepare = getattr(self._classifier, "prepare", None)
        if callable(prepare):
            await prepare()
            version = getattr(self._classifier, "version", None)
            if isinstance(version, str):
                self._classifier_version = version


def _prepared(  # noqa: PLR0913, PLR0917 - one output message's explicit inputs
    job: QueryMessage,
    standalone: str,
    guard: GuardOutcome,
    tier: TierDecision,
    snapshot: GlossarySnapshot,
    classifier_version: str,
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
            bm25Query=bm25_text(standalone, snapshot.entries),
            embeddingText=embedding_text(standalone, snapshot.entries),
            entityIds=list(job.entityIds),
            glossaryVersion=snapshot.version,
            provisionalTier=ProvisionalTier(
                tier=tier.tier,
                reasons=list(tier.reasons),
                confidence=tier.confidence,
                classifierVersion=classifier_version,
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


def _denied_prepared(
    job: QueryMessage,
    refusal: Denial,
    reason: str | None = None,
) -> _Prepared:
    return _Prepared(
        message=_denied(job, refusal),
        reason=reason or refusal.reason_code,
        glossary_expansions=0,
    )


def _audit_entry(
    job: QueryMessage,
    result: PreparedQueryMessage,
    reason: str | None,
    glossary_expansions: int,
    classifier_version: str,
) -> AuditEntry:
    counts: dict[str, int] = {
        "chatTurns": len(job.chatContext),
        "entityIds": len(job.entityIds),
        "prepared": 1 if result.outcome == "prepared" else 0,
    }
    if result.outcome == "prepared":
        counts["glossaryExpansions"] = glossary_expansions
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
        reason_codes=list(result.provisionalTier.reasons) if result.provisionalTier else [],
        glossary_version=result.glossaryVersion,
        classifier_version=classifier_version,
        counts=counts,
    )


__all__ = ["QueryPreparationService"]
