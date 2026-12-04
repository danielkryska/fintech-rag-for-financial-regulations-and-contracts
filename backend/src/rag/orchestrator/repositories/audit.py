"""WORM audit repository: append-only JSON with ``If-None-Match: *``.

A quarantine is a one-shot outcome, so its key is stable per document version and
a redelivery writes nothing. Processing progress entries use a timestamped key
and are only appended when a step actually advanced.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import AuditEntry

_PRECONDITION_FAILED = 412
_ONE_SHOT_STAGES = frozenset({"quarantine"})


class AuditRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def write(self, entry: AuditEntry) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
                    Key=audit_key(entry),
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


def audit_key(entry: AuditEntry) -> str:
    identifier = entry.doc_id or entry.msg_id or "none"
    version = f"-v{entry.doc_version}" if entry.doc_version else ""
    if entry.stage in _ONE_SHOT_STAGES:
        return f"audit/{entry.tenant}/{entry.stage}/{identifier}{version}.json"
    occurred = entry.occurred_at.strftime("%Y%m%dT%H%M%S%fZ")
    return f"audit/{entry.tenant}/{entry.stage}/{occurred}-{identifier}{version}.json"


def _status_code(exc: ClientError) -> int:
    response: Any = exc.response
    if isinstance(response, dict):
        metadata = response.get("ResponseMetadata", {})
        if isinstance(metadata, dict):
            code = metadata.get("HTTPStatusCode")
            if isinstance(code, int):
                return code
    return 0
