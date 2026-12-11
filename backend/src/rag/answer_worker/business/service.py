"""Business logic: generate, re-hydrate, and stream one answer.

The model sees placeholders only. The service appends status/token/citation/
final/error events to the Valkey stream, substitutes known placeholders from
the resolved PII map at stream time (unknown keys stay placeholders), stops on
the cancel key, and commits the final audit plus idempotent quota usage.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from rag.answer_worker.business.models import AnswerAuditRecord, ChatUsage
from rag.answer_worker.business.rehydration import Rehydrator
from rag.answer_worker.repositories.llm import ChatClient
from rag.answer_worker.repositories.stream import AnswerStreamRepository
from rag.answer_worker.uow import AnswerUnitOfWork, UsageRecord
from rag.commons.auth import Claims
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import AnswerRequested, StreamEvent, StreamUsage

logger = logging.getLogger(__name__)

AUDIT_STAGE = "answer"
_CITATION = re.compile(r"\[(\d+)\]")
_ERROR_MESSAGE = "The answer could not be produced. Please try again."

EventType = Literal["status", "token", "citation", "final", "error"]
AuditOutcome = Literal["ok", "denied", "skipped", "failed"]
FinalOutcome = Literal["answered", "retrievalOnly", "insufficientContext", "cancelled", "denied"]

VerifyToken = Callable[[str], Awaitable[Claims]]
UnitOfWorkFactory = Callable[[], AnswerUnitOfWork]


@dataclass
class _Sequence:
    value: int = 0

    def next(self) -> int:
        self.value += 1
        return self.value


@dataclass
class _AnswerState:
    seq: _Sequence = field(default_factory=_Sequence)
    raw_parts: list[str] = field(default_factory=list)
    rehydrator: Rehydrator | None = None


@dataclass(frozen=True, slots=True)
class _Final:
    seq: _Sequence
    fields: dict[str, object]


class AnswerService:
    def __init__(
        self,
        llm: ChatClient,
        stream: AnswerStreamRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        *,
        prompt_version: str,
    ) -> None:
        self._llm = llm
        self._stream = stream
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._prompt_version = prompt_version

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(AnswerRequested)
        token = message.bearer_token
        if token is None:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the message has no on-behalf-of token")
        await self._authenticate(job, token)
        unit_of_work = self._unit_of_work_factory()
        try:
            final = await self._answer(job, unit_of_work)
            await unit_of_work.commit()
            if final is not None:
                await self._publish(job, final.seq, "final", **final.fields)
            await self._expire(job.msgId)
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _authenticate(self, job: AnswerRequested, token: str) -> None:
        claims = await self._verify_token(token)
        if claims.sub != job.userId or not claims.tenant or claims.tenant != job.tenant:
            raise PermanentError(
                ErrorCode.FORBIDDEN,
                "the on-behalf-of token does not match the message",
            )

    async def _answer(
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
    ) -> _Final | None:
        now = datetime.now(UTC)
        if job.outcome == "denied":
            return self._finish_without_model(
                job,
                unit_of_work,
                outcome="denied",
                final_outcome="denied",
                reason=job.reasonCode,
                now=now,
            )
        if job.outcome == "insufficientContext":
            return self._finish_without_model(
                job,
                unit_of_work,
                outcome="skipped",
                final_outcome="insufficientContext",
                reason=job.reasonCode,
                now=now,
            )
        if job.prompt is None or job.citationMap is None or job.piiBlock is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a ready answer has no prompt, citation map, or PII block",
            )
        if job.mode == "retrievalOnly":
            return await self._retrieval_only(job, unit_of_work, now=now)
        return await self._generate(job, unit_of_work, now=now)

    def _finish_without_model(  # noqa: PLR0913 - one outcome's explicit fields
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        *,
        outcome: AuditOutcome,
        final_outcome: FinalOutcome,
        reason: str | None,
        now: datetime,
    ) -> _Final:
        state = _AnswerState()
        self._stage(
            job,
            unit_of_work,
            outcome=outcome,
            sources=[],
            usage=None,
            rehydrated=0,
            unknown_keys=0,
            reason=reason,
            now=now,
        )
        return _Final(seq=state.seq, fields={"outcome": final_outcome})

    async def _retrieval_only(
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        *,
        now: datetime,
    ) -> _Final:
        state = _AnswerState()
        await self._publish(job, state.seq, "status", status="retrieval_only")
        citation_map = job.citationMap or {}
        sources = sorted(set(citation_map.values()))
        for key, chunk_id in sorted(citation_map.items(), key=lambda item: int(item[0])):
            await self._publish(job, state.seq, "citation", n=int(key), chunkId=chunk_id)
        self._stage(
            job,
            unit_of_work,
            outcome="ok",
            sources=sources,
            usage=None,
            rehydrated=0,
            unknown_keys=0,
            reason=None,
            now=now,
        )
        return _Final(
            seq=state.seq,
            fields={
                "outcome": "retrievalOnly",
                "usage": StreamUsage(
                    tokensIn=0,
                    tokensOut=0,
                    model=self._llm.model_id,
                    costUsd=0.0,
                ),
            },
        )

    async def _generate(
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        *,
        now: datetime,
    ) -> _Final | None:
        if job.prompt is None or job.piiBlock is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a ready answer has no prompt or PII block",
            )
        prompt = job.prompt
        values = job.piiBlock
        state = _AnswerState()
        if await self._is_cancelled(job.msgId):
            return self._cancelled(job, unit_of_work, state, now=now)
        await self._publish(job, state.seq, "status", status="generating")
        rehydrator = Rehydrator(values)
        state.rehydrator = rehydrator

        async def on_token(text: str) -> None:
            state.raw_parts.append(text)
            rehydrated = rehydrator.feed(text)
            if rehydrated:
                await self._publish(job, state.seq, "token", text=rehydrated)

        async def is_cancelled() -> bool:
            return await self._is_cancelled(job.msgId)

        try:
            usage = await self._llm.stream(
                prompt,
                on_token=on_token,
                should_cancel=is_cancelled,
            )
        except PermanentError as exc:
            await self._publish(
                job,
                state.seq,
                "error",
                code=str(exc.code),
                message=_ERROR_MESSAGE,
            )
            self._stage(
                job,
                unit_of_work,
                outcome="failed",
                sources=[],
                usage=None,
                rehydrated=0,
                unknown_keys=0,
                reason=str(exc.code),
                now=now,
            )
            return None
        except TransientError as exc:
            await self._publish(
                job,
                state.seq,
                "error",
                code=str(exc.code),
                message=_ERROR_MESSAGE,
            )
            await self._expire(job.msgId)
            raise

        if usage.cancelled:
            return self._cancelled(job, unit_of_work, state, now=now, usage=usage)
        tail = rehydrator.flush()
        if tail:
            state.raw_parts.append(tail)
            await self._publish(job, state.seq, "token", text=tail)
        raw_answer = "".join(state.raw_parts)
        return await self._answered(job, unit_of_work, state, usage, raw_answer, now=now)

    async def _answered(  # noqa: PLR0913 - one outcome's explicit fields
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        state: _AnswerState,
        usage: ChatUsage,
        raw_answer: str,
        *,
        now: datetime,
    ) -> _Final:
        citation_map = job.citationMap or {}
        cited = sorted({int(value) for value in _CITATION.findall(raw_answer)})
        sources: list[str] = []
        for n in cited:
            chunk_id = citation_map.get(str(n))
            if chunk_id is None:
                continue
            sources.append(chunk_id)
            await self._publish(job, state.seq, "citation", n=n, chunkId=chunk_id)
        self._stage(
            job,
            unit_of_work,
            outcome="ok",
            sources=sorted(set(sources)),
            usage=usage,
            rehydrated=state.rehydrator.substitutions if state.rehydrator is not None else 0,
            unknown_keys=state.rehydrator.unknown if state.rehydrator is not None else 0,
            reason=None,
            now=now,
        )
        return _Final(
            seq=state.seq,
            fields={
                "outcome": "answered",
                "usage": StreamUsage(
                    tokensIn=usage.tokens_in,
                    tokensOut=usage.tokens_out,
                    model=usage.model,
                    costUsd=usage.cost_usd,
                ),
            },
        )

    def _cancelled(
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        state: _AnswerState,
        *,
        now: datetime,
        usage: ChatUsage | None = None,
    ) -> _Final:
        self._stage(
            job,
            unit_of_work,
            outcome="skipped",
            sources=[],
            usage=usage,
            rehydrated=state.rehydrator.substitutions if state.rehydrator is not None else 0,
            unknown_keys=state.rehydrator.unknown if state.rehydrator is not None else 0,
            reason="CANCELLED",
            now=now,
        )
        fields: dict[str, object] = {"outcome": "cancelled"}
        if usage is not None:
            fields["usage"] = StreamUsage(
                tokensIn=usage.tokens_in,
                tokensOut=usage.tokens_out,
                model=usage.model,
                costUsd=usage.cost_usd,
            )
        return _Final(seq=state.seq, fields=fields)

    def _stage(  # noqa: PLR0913 - one audit record's explicit fields
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        *,
        outcome: AuditOutcome,
        sources: list[str],
        usage: ChatUsage | None,
        rehydrated: int,
        unknown_keys: int,
        reason: str | None,
        now: datetime,
    ) -> None:
        tokens_in = usage.tokens_in if usage is not None else 0
        tokens_out = usage.tokens_out if usage is not None else 0
        cost = usage.cost_usd if usage is not None else 0.0
        unit_of_work.stage_audit(
            AnswerAuditRecord(
                tenant=job.tenant,
                outcome=outcome,
                msg_id=job.msgId,
                actor_id=job.userId,
                model=self._llm.model_id,
                prompt_version=self._prompt_version,
                sources=sources,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost,
                risk_tier=job.riskTier,
                rehydrated=rehydrated,
                unknown_keys=unknown_keys,
                evaluation=job.evaluation,
                reason_code=reason,
                occurred_at=now,
            )
        )
        unit_of_work.stage_usage(
            UsageRecord(
                tenant=job.tenant,
                user_id=job.userId,
                msg_id=job.msgId,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost,
                now=now,
            )
        )

    async def _publish(
        self,
        job: AnswerRequested,
        seq: _Sequence,
        event_type: EventType,
        **fields: object,
    ) -> None:
        event = StreamEvent.model_validate(
            {
                "msgId": job.msgId,
                "seq": seq.next(),
                "type": event_type,
                **fields,
            }
        )
        await self._stream.xadd(event)

    async def _is_cancelled(self, msg_id: str) -> bool:
        try:
            return await self._stream.is_cancelled(msg_id)
        except Exception as exc:  # a cancel probe must not kill an answer
            logger.warning("answer cancel check failed error=%s", type(exc).__name__)
            return False

    async def _expire(self, msg_id: str) -> None:
        try:
            await self._stream.expire(msg_id)
        except Exception as exc:  # the final is already published; expiry is best effort
            logger.warning("answer stream expiry failed error=%s", type(exc).__name__)


__all__ = ["AnswerService"]
