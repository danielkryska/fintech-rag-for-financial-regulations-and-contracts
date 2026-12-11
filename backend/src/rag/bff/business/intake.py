"""Business logic: accept a question and hand it to PII hydration.

The service resolves entitlements at query time, decides the answer mode from
the quota, writes the question record, intake audit, and the hydration message
as one unit of work, and returns the correlation id and stream path.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from rag.bff.business.quota import QuotaGate
from rag.bff.models import QueryMode, QuestionRecord
from rag.bff.repositories.queue import PII_HYDRATION_QUEUE
from rag.bff.uow import BffUnitOfWork
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import OutgoingMessage, message_attributes
from rag.commons.uow import AuditEntry
from rag.commons.uuid7 import uuid7
from rag.contracts.dtos import (
    Entitlements,
    QueryMessage,
    QuestionAccepted,
    QuestionRequest,
)
from rag.file_service.business.entitlement import EntitlementResolver, require_entitled_groups

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]
IdFactory = Callable[[], str]
TokenExchange = Callable[[str], Awaitable[str]]

_ALL_CLASSES: tuple[str, ...] = ("general", "regulated", "client")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_msg_id() -> str:
    return str(uuid7())


class QuestionIntakeService:
    def __init__(  # noqa: PLR0913 - one intake service's explicit dependencies
        self,
        entitlements: EntitlementResolver,
        quota: QuotaGate,
        unit_of_work_factory: Callable[[], BffUnitOfWork],
        exchange_token: TokenExchange,
        *,
        stream_path: str,
        clock: Clock = _utcnow,
        id_factory: IdFactory = _new_msg_id,
    ) -> None:
        self._entitlements = entitlements
        self._quota = quota
        self._unit_of_work_factory = unit_of_work_factory
        self._exchange_token = exchange_token
        self._stream_path = stream_path.rstrip("/")
        self._clock = clock
        self._id_factory = id_factory

    async def ask(
        self,
        request: QuestionRequest,
        *,
        user_id: str,
        caller_token: str,
        scope: str = "",
    ) -> QuestionAccepted:
        entitlements = await self._entitlements.resolve(user_id)
        require_entitled_groups(entitlements)
        mode = await self._quota.mode_for(tenant=entitlements.tenant, user_id=user_id)
        msg_id = self._id_factory()
        now = self._clock()
        exchanged_token = await self._exchange_token(caller_token)
        contract_entitlements = _contract_entitlements(
            roles=entitlements.roles,
            groups=entitlements.groups,
            scope=scope,
        )
        accepted = QuestionAccepted(
            msgId=msg_id,
            streamUrl=f"{self._stream_path}/{msg_id}",
        )
        unit_of_work = self._unit_of_work_factory()
        try:
            unit_of_work.stage_question(
                QuestionRecord(
                    msg_id=msg_id,
                    user_id=user_id,
                    tenant=entitlements.tenant,
                    created_at=now,
                )
            )
            unit_of_work.add_audit(
                AuditEntry(
                    tenant=entitlements.tenant,
                    stage="intake",
                    outcome="ok",
                    msg_id=msg_id,
                    actor_id=user_id,
                    counts={
                        "questionChars": len(request.question),
                        "chatTurns": len(request.chatContext),
                        "retrievalOnly": 1 if mode == "retrievalOnly" else 0,
                    },
                    occurred_at=now,
                )
            )
            unit_of_work.add_message(
                OutgoingMessage(
                    queue=PII_HYDRATION_QUEUE,
                    body=_query_message(
                        msg_id=msg_id,
                        user_id=user_id,
                        tenant=entitlements.tenant,
                        entitlements=contract_entitlements,
                        mode=mode,
                        request=request,
                    ),
                    group_id=msg_id,
                    dedup_id=msg_id,
                    attributes=message_attributes(exchanged_token),
                )
            )
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise
        return accepted

    async def reject(self, *, user_id: str, tenant: str, reason_code: str) -> None:
        unit_of_work = self._unit_of_work_factory()
        unit_of_work.add_audit(
            AuditEntry(
                tenant=tenant,
                stage="intake",
                outcome="rejected",
                actor_id=user_id,
                reason_code=reason_code,
                counts={"rejected": 1},
                occurred_at=self._clock(),
            )
        )
        try:
            await unit_of_work.commit()
        except Exception as exc:  # the rejection response must still be returned
            logger.warning("intake rejection audit failed error=%s", type(exc).__name__)


def _contract_entitlements(
    *,
    roles: frozenset[str],
    groups: frozenset[str],
    scope: str,
) -> Entitlements:
    try:
        return Entitlements(
            roles=sorted(roles),
            scopes=sorted(set(scope.split())),
            groups=sorted(groups),
            classes=list(_ALL_CLASSES),
        )
    except ValueError as exc:  # a malformed directory entitlement is a closed door
        raise PermanentError(
            ErrorCode.ENTITLEMENT_MISSING,
            "the caller entitlements are malformed",
            cause=exc,
        ) from exc


def _query_message(  # noqa: PLR0913 - one message's explicit fields
    *,
    msg_id: str,
    user_id: str,
    tenant: str,
    entitlements: Entitlements,
    mode: QueryMode,
    request: QuestionRequest,
) -> QueryMessage:
    return QueryMessage(
        msgId=msg_id,
        userId=user_id,
        tenant=tenant,
        entitlements=entitlements,
        mode=mode,
        evaluation=False,
        question=request.question,
        chatContext=request.chatContext,
        entityIds=[],
        redactionCounts={},
        piiBlock="",
        fileIds=list(request.fileIds or []),
    )
