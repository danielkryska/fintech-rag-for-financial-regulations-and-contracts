"""Business logic: redact one question and hand it to query preparation.

Known corpus names resolve to their corpus placeholders; every other mention
gets a message-scoped temporary key whose value travels only in the encrypted
PII block. An ambiguous corpus match is treated as temporary rather than
guessed. The service stages a counts-only audit entry and the redacted
``QueryMessage``, then commits one unit of work.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence

from rag.commons.auth import Claims
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage, OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import ChatTurn, QueryMessage
from rag.pii_hydration.business.limits import validate_limits
from rag.pii_hydration.repositories.pii_block import PiiBlockRepository
from rag.pii_hydration.repositories.queue import QUERY_PREP_QUEUE
from rag.pii_hydration.uow import PiiHydrationUnitOfWork
from rag.pii_worker.business.entity_matching import (
    MatchDecision,
    ambiguous_candidates,
    mention_keys,
    narrow,
)
from rag.pii_worker.business.models import EntityType, Mention
from rag.pii_worker.business.placeholders import render_placeholder, replace_mentions
from rag.pii_worker.business.rule_detectors import detect_rules
from rag.pii_worker.business.span_merge import merge_spans
from rag.pii_worker.repositories.ner import NerRepository
from rag.pii_worker.repositories.registry import EntityRegistryRepository

logger = logging.getLogger(__name__)

AUDIT_STAGE = "pii-hydration"

VerifyToken = Callable[[str], Awaitable[Claims]]
ExchangeToken = Callable[[str], Awaitable[str]]
UnitOfWorkFactory = Callable[[], PiiHydrationUnitOfWork]


class PiiHydrationService:
    def __init__(  # noqa: PLR0913, PLR0917 - one worker's explicit dependencies
        self,
        ner: NerRepository,
        registry: EntityRegistryRepository,
        pii_block: PiiBlockRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        exchange_token: ExchangeToken,
    ) -> None:
        self._ner = ner
        self._registry = registry
        self._pii_block = pii_block
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._exchange_token = exchange_token

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(QueryMessage)
        token = message.bearer_token
        if token is None:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the message has no on-behalf-of token")
        await self._authenticate(job, token)
        unit_of_work = self._unit_of_work_factory()
        try:
            await self._process(job, token, unit_of_work)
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

    async def _process(
        self,
        job: QueryMessage,
        token: str,
        unit_of_work: PiiHydrationUnitOfWork,
    ) -> None:
        validate_limits(job)
        question, turns, entity_ids, counts, temporary = await self._redact(job)
        pii_block = await self._pii_block.encrypt(job.tenant, temporary)
        output = _output_message(job, question, turns, entity_ids, counts, pii_block)
        next_token = await self._exchange_token(token)

        logger.info(
            "pii_hydration msg_id=%s counts=%s temporary_keys=%d",
            job.msgId,
            dict(sorted(counts.items())),
            len(temporary),
        )
        unit_of_work.add_audit(
            AuditEntry(
                tenant=job.tenant,
                stage=AUDIT_STAGE,
                outcome="ok",
                msg_id=job.msgId,
                actor_id=job.userId,
                counts={**dict(sorted(counts.items())), "inReview": 0},
            )
        )
        unit_of_work.add_message(
            OutgoingMessage(
                queue=QUERY_PREP_QUEUE,
                body=output,
                group_id=job.msgId,
                dedup_id=job.msgId,
                attributes=message_attributes(next_token),
            )
        )

    async def _redact(
        self,
        job: QueryMessage,
    ) -> tuple[str, list[str], set[str], Counter[str], dict[str, str]]:
        texts = [job.question] + [turn.text for turn in job.chatContext]
        ner_spans = await self._ner.detect(texts)
        if len(ner_spans) != len(texts):
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the NER provider returned an inconsistent result",
            )
        prepared = [
            merge_spans(text, [detect_rules(text), spans])
            for text, spans in zip(texts, ner_spans, strict=True)
        ]
        all_keys = sorted(
            {key for group in prepared for mention in group for key in mention_keys(mention)}
        )
        candidates = await self._registry.lookup(job.tenant, all_keys) if all_keys else []

        counts: Counter[str] = Counter()
        entity_ids: set[str] = set()
        temporary: dict[str, str] = {}
        temporary_by_key: dict[tuple[EntityType, frozenset[str]], str] = {}
        ordinals: Counter[EntityType] = Counter()
        redacted: list[str] = []
        for text, group in zip(texts, prepared, strict=True):
            replacements: list[tuple[int, int, str]] = []
            for mention in group:
                keys = mention_keys(mention)
                decision, matched = narrow(keys, candidates)
                if decision is MatchDecision.MATCHED and matched is not None:
                    placeholder = render_placeholder(matched.placeholder)
                    entity_ids.add(matched.entity_id)
                else:
                    if decision is MatchDecision.AMBIGUOUS:
                        entity_ids.update(
                            entity.entity_id for entity in ambiguous_candidates(keys, candidates)
                        )
                    placeholder = _temporary_placeholder(
                        mention,
                        keys,
                        temporary_by_key,
                        ordinals,
                        temporary,
                    )
                replacements.append((mention.start, mention.end, placeholder))
                counts[mention.type.value] += 1
            redacted.append(replace_mentions(text, replacements))
        return redacted[0], redacted[1:], entity_ids, counts, temporary


def _temporary_placeholder(
    mention: Mention,
    keys: frozenset[str],
    temporary_by_key: dict[tuple[EntityType, frozenset[str]], str],
    ordinals: Counter[EntityType],
    temporary: dict[str, str],
) -> str:
    dedupe = (mention.type, keys)
    placeholder = temporary_by_key.get(dedupe)
    if placeholder is not None:
        return placeholder
    ordinals[mention.type] += 1
    placeholder = render_placeholder(f"{mention.type.value}_t{ordinals[mention.type]}")
    temporary_by_key[dedupe] = placeholder
    temporary[placeholder] = mention.text
    return placeholder


def _output_message(  # noqa: PLR0913, PLR0917 - one message's explicit fields
    job: QueryMessage,
    question: str,
    turns: Sequence[str],
    entity_ids: set[str],
    counts: Counter[str],
    pii_block: str,
) -> QueryMessage:
    try:
        return QueryMessage(
            msgId=job.msgId,
            userId=job.userId,
            tenant=job.tenant,
            entitlements=job.entitlements,
            mode=job.mode,
            evaluation=job.evaluation,
            question=question,
            chatContext=[
                ChatTurn(role=turn.role, text=text)
                for turn, text in zip(job.chatContext, turns, strict=True)
            ],
            entityIds=sorted(entity_ids),
            redactionCounts=dict(sorted(counts.items())),
            piiBlock=pii_block,
            fileIds=list(job.fileIds or []),
        )
    except ValueError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the hydrated query is invalid",
            cause=exc,
        ) from exc


__all__ = ["PiiHydrationService"]
