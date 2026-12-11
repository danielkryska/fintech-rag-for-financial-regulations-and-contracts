"""WORM audit for PII hydration: one counts-only entry per message.

The key follows ADR-0016: ``audit/<tenant>/<yyyy>/<mm>/<dd>/<msgId>/<stage>/<seq>.json``.
The insert-if-absent write makes a redelivery a no-op; a 412 means the entry is
already present and counts as success. The entry has no field for question,
chat, or PII values.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.uow import AuditEntry

STAGE = "pii-hydration"
_PRECONDITION_FAILED = 412


def audit_key(tenant: str, msg_id: str, occurred_at: datetime) -> str:
    at = occurred_at.astimezone(UTC)
    return f"audit/{tenant}/{at:%Y/%m/%d}/{msg_id}/{STAGE}/1.json"


class PiiHydrationAuditRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def write(self, entry: AuditEntry) -> None:
        if not entry.msg_id:
            raise PermanentError(ErrorCode.VALIDATION_FAILED, "the audit entry has no message id")
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
                    Key=audit_key(entry.tenant, entry.msg_id, entry.occurred_at),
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
