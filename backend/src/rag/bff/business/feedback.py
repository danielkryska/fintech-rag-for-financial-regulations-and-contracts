"""Business logic: store the asker's thumb rating for a message.

Only the authenticated asker may rate; a missing message or another user's
message is a 404 (no existence leak). A down rating needs a machine-readable
reason code; free text is rejected by the contract DTO. A re-submission
overwrites the asker's previous rating for the same message.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from rag.bff.models import FeedbackRecord
from rag.bff.repositories.questions import QuestionsRepository
from rag.bff.uow import BffUnitOfWork
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import Feedback

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class FeedbackService:
    def __init__(
        self,
        questions: QuestionsRepository,
        unit_of_work_factory: Callable[[], BffUnitOfWork],
        *,
        clock: Clock = _utcnow,
    ) -> None:
        self._questions = questions
        self._unit_of_work_factory = unit_of_work_factory
        self._clock = clock

    async def submit(self, request: Feedback, *, user_id: str) -> None:
        if request.rating == "down" and not request.reasonCode:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "a down rating needs a reason code",
            )
        question = await self._questions.get(request.msgId)
        if question is None or question.user_id != user_id:
            raise PermanentError(ErrorCode.NOT_FOUND, "the message was not found")
        now = self._clock()
        unit_of_work = self._unit_of_work_factory()
        try:
            unit_of_work.stage_feedback(
                FeedbackRecord(
                    msg_id=request.msgId,
                    user_id=user_id,
                    tenant=question.tenant,
                    rating=request.rating,
                    reason_code=request.reasonCode,
                    updated_at=now,
                )
            )
            unit_of_work.add_audit(
                AuditEntry(
                    tenant=question.tenant,
                    stage="feedback",
                    outcome="ok",
                    msg_id=request.msgId,
                    actor_id=user_id,
                    reason_code=request.reasonCode,
                    counts={request.rating: 1},
                    occurred_at=now,
                )
            )
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise
