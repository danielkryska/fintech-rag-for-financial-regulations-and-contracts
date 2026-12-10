from __future__ import annotations

from rag.bff.models import FeedbackRecord, QuestionRecord
from rag.bff.repositories.feedback import FeedbackRepository
from rag.bff.repositories.questions import QuestionsRepository
from rag.bff.repositories.queue import HydrationQueueRepository
from rag.commons.uow import UnitOfWork
from rag.file_service.repositories.audit import AuditRepository


class BffUnitOfWork(UnitOfWork):
    def __init__(
        self,
        questions: QuestionsRepository,
        audit: AuditRepository,
        queue: HydrationQueueRepository,
        feedback: FeedbackRepository | None = None,
    ) -> None:
        super().__init__()
        self._questions = questions
        self._audit = audit
        self._queue = queue
        self._feedback = feedback
        self._question: QuestionRecord | None = None
        self._feedback_record: FeedbackRecord | None = None

    def stage_question(self, record: QuestionRecord) -> None:
        self._question = record

    def stage_feedback(self, record: FeedbackRecord) -> None:
        self._feedback_record = record

    async def _commit(self) -> None:
        if self._question is not None:
            await self._questions.put(self._question)
        if self._feedback_record is not None and self._feedback is not None:
            await self._feedback.put(self._feedback_record)
        for entry in self.audit_entries:
            await self._audit.write(entry)
        for message in self.outgoing_messages:
            await self._queue.send(message)
