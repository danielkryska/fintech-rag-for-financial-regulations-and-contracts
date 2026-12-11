from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rag.answer_worker.business.models import AnswerAuditRecord
from rag.answer_worker.repositories.audit import AnswerAuditRepository
from rag.answer_worker.repositories.quota import AnswerUsageRepository
from rag.commons.uow import UnitOfWork


@dataclass(frozen=True, slots=True)
class UsageRecord:
    tenant: str
    user_id: str
    msg_id: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    now: datetime


class AnswerUnitOfWork(UnitOfWork):
    def __init__(
        self,
        audit: AnswerAuditRepository,
        usage: AnswerUsageRepository,
    ) -> None:
        super().__init__()
        self._audit = audit
        self._usage = usage
        self._record: AnswerAuditRecord | None = None
        self._usage_record: UsageRecord | None = None

    def stage_audit(self, record: AnswerAuditRecord) -> None:
        self._record = record

    def stage_usage(self, record: UsageRecord) -> None:
        self._usage_record = record

    async def _commit(self) -> None:
        if self._record is not None:
            await self._audit.write(self._record)
        if self._usage_record is not None:
            usage = self._usage_record
            await self._usage.add_usage(
                tenant=usage.tenant,
                user_id=usage.user_id,
                msg_id=usage.msg_id,
                tokens_in=usage.tokens_in,
                tokens_out=usage.tokens_out,
                cost_usd=usage.cost_usd,
                now=usage.now,
            )
