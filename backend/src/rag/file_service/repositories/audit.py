"""WORM audit repository: append-only JSON with ``If-None-Match: *``.

A create-only write makes the audit store effectively write-once; an HTTP 412
means the same audit entry already exists and is treated as success.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import AuditEntry

_PRECONDITION_FAILED = 412


class AuditRepository:
    """Writes one immutable audit entry per document-stage event."""

    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def write(self, entry: AuditEntry) -> None:
        """Write ``entry`` unless an identical key already exists."""
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
                    Key=_audit_key(entry),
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

    @property
    def bucket(self) -> str:
        """The audit bucket name (used by the wiring and tests)."""
        return self._bucket


_ONE_SHOT_STAGES = frozenset({"upload", "archive", "registration"})


def _audit_key(entry: AuditEntry) -> str:
    """Return a key that is stable for a one-shot transition and unique per update."""
    identifier = entry.doc_id or entry.msg_id or "none"
    if entry.stage in _ONE_SHOT_STAGES:
        return f"audit/{entry.tenant}/{entry.stage}/{identifier}.json"
    occurred = entry.occurred_at.strftime("%Y%m%dT%H%M%S%fZ")
    return f"audit/{entry.tenant}/{entry.stage}/{occurred}-{identifier}.json"


def _status_code(exc: ClientError) -> int:
    response: Any = exc.response
    if isinstance(response, dict):
        metadata = response.get("ResponseMetadata", {})
        if isinstance(metadata, dict):
            code = metadata.get("HTTPStatusCode")
            if isinstance(code, int):
                return code
    return 0
