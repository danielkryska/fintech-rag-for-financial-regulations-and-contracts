from __future__ import annotations

import asyncio

from bff_fakes import NOW, FakeAudit, FakeFeedback, FakeQuestions, FakeQueue

from rag.bff import app as app_module
from rag.bff.app import build_application
from rag.bff.models import FeedbackRecord, QuestionRecord
from rag.bff.uow import BffUnitOfWork
from rag.commons.messaging import OutgoingMessage
from rag.commons.settings import Settings
from rag.commons.uow import AuditEntry


def test_build_application_wires_without_network_calls() -> None:
    settings = Settings(
        service_name="rag-bff-test",
        questions_table="rag-questions-test",
        quota_table="rag-quota-test",
        feedback_table="rag-feedback-test",
        chunks_table="rag-chunks-test",
        pii_hydration_queue_url="http://localhost:4566/000000000000/rag-pii-hydration.fifo",
        aws_endpoint_url="http://localhost:4566",
        keycloak_url="http://localhost:8080",
    )

    application = build_application(settings)

    assert application.intake is not None
    assert application.feedback is not None
    assert application.chunks is not None
    assert application.cors_allow_origin == settings.cors_allow_origin


def test_build_application_exchanges_for_the_hydration_audience(
    monkeypatch,
) -> None:
    calls: list[tuple[str, str]] = []

    class RecordingAuth:
        def __init__(self, settings: Settings) -> None:
            self._settings = settings

        async def exchange_token(
            self,
            subject_token: str,
            *,
            audience: str,
            scope: str | None = None,
        ) -> str:
            calls.append((subject_token, audience))
            return "exchanged-token"

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    settings = Settings(
        questions_table="rag-questions-test",
        quota_table="rag-quota-test",
        pii_hydration_audience="rag-pii-hydration-test",
    )

    application = build_application(settings)
    exchanged = asyncio.run(application.intake._exchange_token("caller-token"))

    assert exchanged == "exchanged-token"
    assert calls == [("caller-token", "rag-pii-hydration-test")]


def test_unit_of_work_writes_the_question_audit_and_message_once() -> None:
    questions = FakeQuestions()
    audit = FakeAudit()
    queue = FakeQueue()
    unit_of_work = BffUnitOfWork(questions, audit, queue)  # type: ignore[arg-type]
    unit_of_work.stage_question(
        QuestionRecord(msg_id="msg-1", user_id="u-1", tenant="acme", created_at=NOW)
    )
    unit_of_work.add_audit(AuditEntry(tenant="acme", stage="intake", msg_id="msg-1"))
    unit_of_work.add_message(
        OutgoingMessage(queue="rag-pii-hydration.fifo", body={"msgId": "msg-1"})
    )

    asyncio.run(unit_of_work.commit())
    asyncio.run(unit_of_work.commit())

    assert len(questions.records) == 1
    assert len(audit.entries) == 1
    assert len(queue.messages) == 1


def test_unit_of_work_rollback_writes_nothing() -> None:
    questions = FakeQuestions()
    audit = FakeAudit()
    queue = FakeQueue()
    unit_of_work = BffUnitOfWork(questions, audit, queue)  # type: ignore[arg-type]
    unit_of_work.stage_question(
        QuestionRecord(msg_id="msg-1", user_id="u-1", tenant="acme", created_at=NOW)
    )

    asyncio.run(unit_of_work.rollback())

    assert questions.records == []
    assert audit.entries == []
    assert queue.messages == []


def test_unit_of_work_writes_feedback_and_audit_once() -> None:
    questions = FakeQuestions()
    audit = FakeAudit()
    queue = FakeQueue()
    feedback = FakeFeedback()
    unit_of_work = BffUnitOfWork(questions, audit, queue, feedback)  # type: ignore[arg-type]
    unit_of_work.stage_feedback(
        FeedbackRecord(
            msg_id="msg-1",
            user_id="u-1",
            tenant="acme",
            rating="up",
            reason_code=None,
            updated_at=NOW,
        )
    )
    unit_of_work.add_audit(AuditEntry(tenant="acme", stage="feedback", msg_id="msg-1"))

    asyncio.run(unit_of_work.commit())
    asyncio.run(unit_of_work.commit())

    assert len(feedback.records) == 1
    assert len(audit.entries) == 1
    assert questions.records == []
    assert queue.messages == []
