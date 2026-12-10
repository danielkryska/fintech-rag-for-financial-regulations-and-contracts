from __future__ import annotations

import asyncio

import pytest
from bff_fakes import (
    MSG_ID,
    NOW,
    FakeAudit,
    FakeFeedback,
    FakeQuestions,
    FakeQueue,
    FixedClock,
)

from rag.bff.business.feedback import FeedbackService
from rag.bff.models import QuestionRecord
from rag.bff.uow import BffUnitOfWork
from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import Feedback

USER_ID = "u-1017"


def _question(**overrides: object) -> QuestionRecord:
    values: dict[str, object] = {
        "msg_id": MSG_ID,
        "user_id": USER_ID,
        "tenant": "acme",
        "created_at": NOW,
    }
    values.update(overrides)
    return QuestionRecord(**values)  # type: ignore[arg-type]


def _feedback(**overrides: object) -> Feedback:
    values: dict[str, object] = {"msgId": MSG_ID, "rating": "up", "reasonCode": None}
    values.update(overrides)
    return Feedback.model_validate(values)


class Harness:
    def __init__(self, question: QuestionRecord | None = None) -> None:
        self.questions = FakeQuestions([question or _question()])
        self.audit = FakeAudit()
        self.queue = FakeQueue()
        self.feedback = FakeFeedback()

        def unit_of_work() -> BffUnitOfWork:
            return BffUnitOfWork(  # type: ignore[arg-type]
                self.questions,
                self.audit,
                self.queue,
                self.feedback,
            )

        self.service = FeedbackService(
            self.questions,  # type: ignore[arg-type]
            unit_of_work,
            clock=FixedClock(),
        )


def test_an_up_rating_is_stored_for_the_asker() -> None:
    state = Harness()

    asyncio.run(state.service.submit(_feedback(), user_id=USER_ID))

    assert len(state.feedback.records) == 1
    record = state.feedback.records[0]
    assert record.msg_id == MSG_ID
    assert record.user_id == USER_ID
    assert record.tenant == "acme"
    assert record.rating == "up"
    assert record.reason_code is None
    assert state.queue.messages == []
    entry = state.audit.entries[0]
    assert entry.stage == "feedback"
    assert entry.outcome == "ok"
    assert entry.counts == {"up": 1}


def test_a_down_rating_carries_its_reason_code() -> None:
    state = Harness()

    asyncio.run(
        state.service.submit(
            _feedback(rating="down", reasonCode="WRONG_CLAUSE"),
            user_id=USER_ID,
        )
    )

    record = state.feedback.records[0]
    assert record.rating == "down"
    assert record.reason_code == "WRONG_CLAUSE"
    assert state.audit.entries[0].reason_code == "WRONG_CLAUSE"
    assert state.audit.entries[0].counts == {"down": 1}


def test_a_down_rating_without_a_reason_is_rejected() -> None:
    state = Harness()

    with pytest.raises(PermanentError) as raised:
        asyncio.run(state.service.submit(_feedback(rating="down"), user_id=USER_ID))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.feedback.records == []
    assert state.audit.entries == []


def test_another_user_cannot_rate_the_message() -> None:
    state = Harness()

    with pytest.raises(PermanentError) as raised:
        asyncio.run(state.service.submit(_feedback(), user_id="someone-else"))

    assert raised.value.code is ErrorCode.NOT_FOUND
    assert state.feedback.records == []
    assert state.audit.entries == []


def test_a_missing_message_is_404() -> None:
    state = Harness()
    state.questions.records = []

    with pytest.raises(PermanentError) as raised:
        asyncio.run(state.service.submit(_feedback(), user_id=USER_ID))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_a_resubmission_overwrites_the_previous_rating() -> None:
    state = Harness()

    asyncio.run(state.service.submit(_feedback(), user_id=USER_ID))
    asyncio.run(
        state.service.submit(
            _feedback(rating="down", reasonCode="WRONG_CLAUSE"),
            user_id=USER_ID,
        )
    )

    assert len(state.feedback.records) == 2
    assert state.feedback.records[-1].rating == "down"
    assert state.feedback.records[-1].reason_code == "WRONG_CLAUSE"
    assert len(state.audit.entries) == 2


def test_the_feedback_audit_has_no_free_text() -> None:
    state = Harness()

    asyncio.run(state.service.submit(_feedback(), user_id=USER_ID))

    rendered = state.audit.entries[0].model_dump_json()
    assert "comment" not in rendered
    assert "text" not in rendered
    assert MSG_ID in rendered
