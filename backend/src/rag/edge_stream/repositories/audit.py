"""WORM stream audit: open, close, cancel, and quota decisions only."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import AuditEntry

STAGE = "stream"
_PRECONDITION_FAILED = 412


def audit_key(tenant: str, msg_id: str, occurred_at: datetime, kind: str) -> str:
    at = occurred_at.astimezone(UTC)
    return f"audit/{tenant}/{at:%Y/%m/%d}/{msg_id}/{STAGE}/{kind}.json"


class StreamAuditRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def write(self, entry: AuditEntry, *, kind: str) -> None:
        if not entry.msg_id:
            raise ValueError("the audit entry has no message id")
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
                    Key=audit_key(entry.tenant, entry.msg_id, entry.occurred_at, kind),
                    Body=entry.model_dump_json(by_alias=True).encode("utf-8"),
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
