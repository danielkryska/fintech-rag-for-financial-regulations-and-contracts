"""Business logic: generate a validated answer, re-hydrate it, and stream it.

The model sees placeholders only and returns one JSON object
(``{segments[], citations[]}``). The worker parses and validates the schema,
the placeholders, the citation numbers, and PII-like strings, verifies the
claims when the NLI repository is configured, regenerates once (a low tier
escalates to the standard model once), and only then substitutes placeholders
and streams status/token/citation/final/error events. The final audit and
idempotent quota usage are committed before the final event.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from rag.answer_worker.business.answer_schema import AnswerPayload, parse_answer_payload
from rag.answer_worker.business.model_routing import attempt_models
from rag.answer_worker.business.models import AnswerAuditRecord, ChatUsage
from rag.answer_worker.business.rehydration import Rehydrator
from rag.answer_worker.business.validation import ValidationResult, validate_payload
from rag.answer_worker.repositories.llm import ChatClient
from rag.answer_worker.repositories.stream import AnswerStreamRepository
from rag.answer_worker.repositories.verify import VerifyRepository, VerifyStatus
from rag.answer_worker.uow import AnswerUnitOfWork, UsageRecord
from rag.commons.auth import Claims
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import AnswerPrompt, AnswerRequested, StreamEvent, StreamUsage

logger = logging.getLogger(__name__)

AUDIT_STAGE = "answer"
_CITATION = re.compile(r"\[(\d+)\]")
_ERROR_MESSAGE = "The answer could not be produced. Please try again."

EventType = Literal["status", "token", "citation", "final", "error"]
AuditOutcome = Literal["ok", "denied", "skipped", "failed"]
FinalOutcome = Literal["answered", "retrievalOnly", "insufficientContext", "cancelled", "denied"]

VerifyToken = Callable[[str], Awaitable[Claims]]
UnitOfWorkFactory = Callable[[], AnswerUnitOfWork]
AnswerValidator = Callable[
    [AnswerPayload, Sequence[str], Mapping[str, str]],
    ValidationResult,
]

INVALID_JSON = "INVALID_JSON"
NOT_ENTAILED = "NOT_ENTAILED"
CANCELLED = "CANCELLED"
STREAM_CHUNK_CHARS = 512


@dataclass
class _Sequence:
    value: int = 0

    def next(self) -> int:
        self.value += 1
        return self.value


@dataclass
class _AnswerState:
    seq: _Sequence = field(default_factory=_Sequence)


@dataclass(frozen=True, slots=True)
class _Final:
    seq: _Sequence
    fields: dict[str, object]


class AnswerService:
    def __init__(  # noqa: PLR0913 - one worker's explicit dependencies
        self,
        llm: ChatClient,
        stream: AnswerStreamRepository,
        unit_of_work_factory: UnitOfWorkFactory,
        verify_token: VerifyToken,
        *,
        prompt_version: str,
        low_model: str | None = None,
        verifier: VerifyRepository | None = None,
        validator: AnswerValidator = validate_payload,
    ) -> None:
        self._llm = llm
        self._stream = stream
        self._unit_of_work_factory = unit_of_work_factory
        self._verify_token = verify_token
        self._prompt_version = prompt_version
        self._low_model = low_model or llm.model_id
        self._verifier = verifier
        self._validator = validator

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
        if job.prompt is None or job.piiBlock is None or job.citationMap is None:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a ready answer has no prompt, citation map, or PII block",
            )
        prompt = job.prompt
        citation_map = job.citationMap
        values = job.piiBlock
        state = _AnswerState()
        if await self._is_cancelled(job.msgId):
            return self._cancelled(job, unit_of_work, state, now=now)
        await self._publish(job, state.seq, "status", status="generating")

        usage: ChatUsage | None = None
        escalated = 0
        last_reason = INVALID_JSON
        for model, escalation in attempt_models(
            job.riskTier,
            standard_model=None,
            low_model=self._low_model,
        ):
            if escalation:
                escalated = 1
            try:
                attempt_usage, raw_answer = await self._collect(job, prompt, model=model)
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
                    usage=usage,
                    rehydrated=0,
                    unknown_keys=0,
                    reason=str(exc.code),
                    model=model,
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
            usage = attempt_usage if usage is None else _sum_usage(usage, attempt_usage)
            if attempt_usage.cancelled:
                return self._cancelled(job, unit_of_work, state, now=now, usage=usage)

            payload = parse_answer_payload(raw_answer)
            if payload is None:
                last_reason = INVALID_JSON
                continue
            validation = self._validator(payload, prompt.allowedKeys, citation_map)
            if not validation.ok:
                last_reason = validation.reason or INVALID_JSON
                continue
            verdict = await self._verify(payload, prompt, citation_map)
            if verdict == "not_ready":
                await self._publish(
                    job,
                    state.seq,
                    "error",
                    code=str(ErrorCode.NOT_READY),
                    message=_ERROR_MESSAGE,
                )
                await self._expire(job.msgId)
                raise TransientError(
                    ErrorCode.NOT_READY,
                    "the claim-verification model is not loaded; the answer is held",
                )
            if verdict == "not_entailed":
                last_reason = NOT_ENTAILED
                continue
            return await self._publish_answer(
                job,
                unit_of_work,
                state,
                usage,
                payload,
                citation_map,
                values,
                escalated=escalated,
                now=now,
            )

        self._stage(
            job,
            unit_of_work,
            outcome="skipped",
            sources=[],
            usage=usage,
            rehydrated=0,
            unknown_keys=0,
            reason=last_reason,
            escalated=escalated,
            now=now,
        )
        return _Final(seq=state.seq, fields={"outcome": "insufficientContext"})

    async def _publish_answer(  # noqa: PLR0913, PLR0917 - one accepted answer's explicit fields
        self,
        job: AnswerRequested,
        unit_of_work: AnswerUnitOfWork,
        state: _AnswerState,
        usage: ChatUsage,
        payload: AnswerPayload,
        citation_map: Mapping[str, str],
        values: Mapping[str, str],
        *,
        escalated: int,
        now: datetime,
    ) -> _Final:
        rehydrator = Rehydrator(values)
        answer = payload.text
        for start in range(0, len(answer), STREAM_CHUNK_CHARS):
            text = rehydrator.feed(answer[start : start + STREAM_CHUNK_CHARS])
            if text:
                await self._publish(job, state.seq, "token", text=text)
        tail = rehydrator.flush()
        if tail:
            await self._publish(job, state.seq, "token", text=tail)

        numbers = _citation_numbers(payload)
        sources: list[str] = []
        for number in sorted(numbers):
            chunk_id = citation_map[str(number)]
            sources.append(chunk_id)
            await self._publish(job, state.seq, "citation", n=number, chunkId=chunk_id)
        self._stage(
            job,
            unit_of_work,
            outcome="ok",
            sources=sorted(set(sources)),
            usage=usage,
            rehydrated=rehydrator.substitutions,
            unknown_keys=rehydrator.unknown,
            reason=None,
            escalated=escalated,
            model=usage.model,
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

    async def _collect(
        self,
        job: AnswerRequested,
        prompt: AnswerPrompt,
        *,
        model: str | None,
    ) -> tuple[ChatUsage, str]:
        parts: list[str] = []

        async def on_token(text: str) -> None:
            parts.append(text)

        async def is_cancelled() -> bool:
            return await self._is_cancelled(job.msgId)

        usage = await self._llm.stream(
            prompt,
            on_token=on_token,
            should_cancel=is_cancelled,
            model=model,
        )
        return usage, "".join(parts)

    async def _verify(
        self,
        payload: AnswerPayload,
        prompt: AnswerPrompt,
        citation_map: Mapping[str, str],
    ) -> VerifyStatus:
        if self._verifier is None:
            return "entailed"
        numbers = _citation_numbers(payload)
        passages = [passage.text for passage in prompt.passages if passage.n in numbers]
        if not passages:
            return "not_entailed"
        return await self._verifier.verify(payload.segments, passages)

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
            rehydrated=0,
            unknown_keys=0,
            reason=CANCELLED,
            model=usage.model if usage is not None else None,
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
        escalated: int = 0,
        model: str | None = None,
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
                model=model or self._llm.model_id,
                prompt_version=self._prompt_version,
                sources=sources,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost,
                risk_tier=job.riskTier,
                risk_reasons=list(job.riskReasons or []),
                classifier_version=job.classifierVersion,
                evidence_version=job.evidenceVersion,
                rehydrated=rehydrated,
                unknown_keys=unknown_keys,
                escalated=escalated,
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


def _citation_numbers(payload: AnswerPayload) -> set[int]:
    return set(payload.citations) | {int(value) for value in _CITATION.findall(payload.text)}


def _sum_usage(first: ChatUsage, second: ChatUsage) -> ChatUsage:
    return ChatUsage(
        tokens_in=first.tokens_in + second.tokens_in,
        tokens_out=first.tokens_out + second.tokens_out,
        model=second.model,
        cost_usd=first.cost_usd + second.cost_usd,
        cancelled=second.cancelled,
    )


__all__ = ["AnswerService"]
