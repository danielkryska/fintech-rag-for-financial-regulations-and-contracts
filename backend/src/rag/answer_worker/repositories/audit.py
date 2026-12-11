"""Final answer audit: one WORM object per message id, counts and ids only."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from rag.answer_worker.business.models import AnswerAuditRecord
from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

_PRECONDITION_FAILED = 412


def audit_key(tenant: str, msg_id: str, occurred_at: datetime) -> str:
    at = occurred_at.astimezone(UTC)
    return f"audit/{tenant}/{at:%Y/%m/%d}/{msg_id}/answer/1.json"


class AnswerAuditRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def write(self, record: AnswerAuditRecord) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
                    Key=audit_key(record.tenant, record.msg_id, record.occurred_at),
                    Body=record.model_dump_json(by_alias=True).encode("utf-8"),
                    ContentType="application/json",
                    IfNoneMatch="*",
                )
        except ClientError as exc:
            if _status_code(exc) == _PRECONDITION_FAILED:
                return
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the audit store is unavailable",
                cause=exc,
            ) from exc


def _status_code(exc: ClientError) -> int:
    response: Any = exc.response
    if isinstance(response, dict):
        metadata = response.get("ResponseMetadata", {})
        if isinstance(metadata, dict):
            code = metadata.get("HTTPStatusCode")
            if isinstance(code, int):
                return code
    return 0
