"""Business logic: authorize the stream, frame SSE events, and cancel.

The edge is stateless. It verifies the caller, checks ownership in
``rag-questions``, performs the second read-only quota check, replays from
``Last-Event-ID``, drops duplicate sequence numbers, sends a keepalive while the
stream is idle, and writes counts-only audit entries. It never writes usage.
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal

from rag.commons.auth import Claims
from rag.commons.errors import AppError, ErrorCode, PermanentError
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import StreamEvent
from rag.edge_stream.business.models import StreamSession
from rag.edge_stream.business.sse import keepalive_frame, parse_last_event_id, sse_frame
from rag.edge_stream.repositories.audit import StreamAuditRepository
from rag.edge_stream.repositories.questions import QuestionRecord, QuestionRepository
from rag.edge_stream.repositories.quota import QuotaCheckRepository
from rag.edge_stream.repositories.stream import EdgeStreamRepository

logger = logging.getLogger(__name__)

AUDIT_STAGE = "stream"

VerifyToken = Callable[[str], Awaitable[Claims]]
AuditOutcome = Literal["ok", "denied", "skipped", "failed"]


class EdgeStreamService:
    def __init__(  # noqa: PLR0913 - one service's explicit dependencies
        self,
        questions: QuestionRepository,
        quota: QuotaCheckRepository,
        stream: EdgeStreamRepository,
        audit: StreamAuditRepository,
        verify_token: VerifyToken,
        *,
        idle_timeout_seconds: int,
        keepalive_seconds: int,
        block_ms: int,
        cancel_ttl_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._questions = questions
        self._quota = quota
        self._stream = stream
        self._audit = audit
        self._verify_token = verify_token
        self._idle_timeout = idle_timeout_seconds
        self._keepalive = keepalive_seconds
        self._block_ms = block_ms
        self._cancel_ttl = cancel_ttl_seconds
        self._clock = clock

    async def prepare(
        self,
        msg_id: str,
        token: str,
        last_event_id: str | None,
    ) -> StreamSession:
        claims = await self._verify_token(token)
        question = await self._require_question(msg_id, claims)
        budget_notice = False
        decision: Literal["allow", "exhausted", "unavailable"] = "allow"
        try:
            decision = await self._quota.check(question.tenant, claims.sub)
        except AppError as exc:
            decision = "unavailable"
            logger.warning("edge quota unavailable code=%s", exc.code)
        if decision == "exhausted":
            budget_notice = True
            await self._audit.write(
                _entry(question, "denied", "QUOTA_EXHAUSTED", {"budgetExhausted": 1}),
                kind="quota_budget_exhausted",
            )
        elif decision == "unavailable":
            await self._audit.write(
                _entry(question, "skipped", "QUOTA_UNAVAILABLE", {"quotaUnavailable": 1}),
                kind="quota_unavailable",
            )
        await self._stream.ping()
        await self._audit.write(_entry(question, "ok", None, {"open": 1}), kind="open")
        return StreamSession(
            msg_id=msg_id,
            tenant=question.tenant,
            user_id=claims.sub,
            last_id=parse_last_event_id(last_event_id),
            budget_notice=budget_notice,
        )

    async def frames(self, session: StreamSession) -> AsyncIterator[str]:
        if session.budget_notice:
            # The contract's seq starts at 1, so this synthetic notice reuses
            # seq 1; the UI dedupes worker events by (type, seq), not seq alone.
            yield sse_frame(
                None,
                StreamEvent(
                    msgId=session.msg_id,
                    seq=1,
                    type="status",
                    status="budget_exhausted",
                ),
            )
        last_id = session.last_id
        last_seq = session.last_seq
        last_event_at = self._clock()
        last_keepalive = last_event_at
        events_relayed = 0
        outcome: AuditOutcome = "ok"
        reason: str | None = None
        while True:
            try:
                entries = await self._stream.read(
                    session.msg_id,
                    last_id,
                    block_ms=self._block_ms,
                )
            except AppError:
                yield sse_frame(
                    None,
                    StreamEvent(
                        msgId=session.msg_id,
                        seq=last_seq + 1,
                        type="error",
                        code="STREAM_UNAVAILABLE",
                        message="The answer stream is unavailable.",
                    ),
                )
                outcome = "failed"
                reason = "STREAM_UNAVAILABLE"
                break
            now = self._clock()
            if entries:
                done = False
                for entry_id, data in entries:
                    event = _parse_event(data)
                    if event is None:
                        continue
                    if event.msgId != session.msg_id or event.seq <= last_seq:
                        continue
                    last_seq = event.seq
                    last_id = entry_id
                    last_event_at = now
                    last_keepalive = now
                    events_relayed += 1
                    yield sse_frame(entry_id, event)
                    if event.type in {"final", "error"}:
                        done = True
                        break
                if done:
                    break
                continue
            if now - last_event_at >= self._idle_timeout:
                outcome = "skipped"
                reason = "IDLE_TIMEOUT"
                break
            if now - last_keepalive >= self._keepalive:
                yield keepalive_frame()
                last_keepalive = now
        try:
            await self._audit.write(
                AuditEntry(
                    tenant=session.tenant,
                    stage=AUDIT_STAGE,
                    outcome=outcome,
                    msg_id=session.msg_id,
                    actor_id=session.user_id,
                    reason_code=reason,
                    counts={
                        "events": events_relayed,
                        "reconnect": 1 if session.last_id != "0-0" else 0,
                    },
                ),
                kind="close",
            )
        except AppError as exc:
            logger.warning("edge close audit failed code=%s", exc.code)

    async def cancel(self, msg_id: str, token: str) -> None:
        claims = await self._verify_token(token)
        question = await self._require_question(msg_id, claims)
        await self._stream.set_cancel(msg_id, self._cancel_ttl)
        await self._audit.write(_entry(question, "ok", None, {"cancel": 1}), kind="cancel")

    async def _require_question(self, msg_id: str, claims: Claims) -> QuestionRecord:
        question = await self._questions.get(msg_id)
        if (
            question is None
            or question.user_id != claims.sub
            or not claims.tenant
            or claims.tenant != question.tenant
        ):
            raise PermanentError(ErrorCode.NOT_FOUND, "the message was not found")
        return question


def _parse_event(data: str) -> StreamEvent | None:
    try:
        return StreamEvent.model_validate_json(data)
    except ValueError:
        return None


def _entry(
    question: QuestionRecord,
    outcome: AuditOutcome,
    reason: str | None,
    counts: dict[str, int],
) -> AuditEntry:
    return AuditEntry(
        tenant=question.tenant,
        stage=AUDIT_STAGE,
        outcome=outcome,
        msg_id=question.msg_id,
        actor_id=question.user_id,
        reason_code=reason,
        counts=counts,
        occurred_at=datetime.now(UTC),
    )


__all__ = ["EdgeStreamService"]
