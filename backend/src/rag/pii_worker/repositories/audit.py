"""WORM audit for redaction: one stable key per document version.

The entry records the tenant, document ids, and redaction counts only. The
one-shot ``If-None-Match`` write makes a redelivery a no-op without needing a
timestamp in the key. Presence of the object also marks the redaction audit as
written.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import AuditEntry

_PRECONDITION_FAILED = 412
STAGE = "redaction"


def audit_key(tenant: str, doc_id: str, version: int) -> str:
    return f"audit/{tenant}/{STAGE}/{doc_id}-v{version}.json"


class PiiAuditRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def write(self, entry: AuditEntry) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
                    Key=audit_key(entry.tenant, entry.doc_id or "", entry.doc_version or 0),
                    Body=entry.model_dump_json(by_alias=True).encode("utf-8"),
                    ContentType="application/json",
                    IfNoneMatch="*",
                )
        except ClientError as exc:
            if _status_code(exc) == _PRECONDITION_FAILED:
                return
            raise _store_unavailable(exc) from exc


def _status_code(exc: ClientError) -> int:
    response: Any = exc.response
    if isinstance(response, dict):
        metadata = response.get("ResponseMetadata", {})
        if isinstance(metadata, dict):
            code = metadata.get("HTTPStatusCode")
            if isinstance(code, int):
                return code
    return 0


def _store_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the audit store is unavailable",
        cause=exc,
    )
