"""WORM audit for promotion: one stable key per document version.

The entry records ids and counts only. ``If-None-Match: *`` makes the write
one-shot, so a redelivery neither duplicates the entry nor needs a timestamp in
the key. Presence of this object is also the promotion's completion marker.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.uow import AuditEntry

_PRECONDITION_FAILED = 412
_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
STAGE = "promotion"


def audit_key(tenant: str, doc_id: str, version: int) -> str:
    return f"audit/{tenant}/{STAGE}/{doc_id}-v{version}.json"


class PromotionAuditRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def exists(self, tenant: str, doc_id: str, version: int) -> bool:
        try:
            async with self._session.client("s3") as client:
                await client.head_object(
                    Bucket=self._bucket,
                    Key=audit_key(tenant, doc_id, version),
                )
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                return False
            raise _store_unavailable(exc) from exc
        return True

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


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))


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
