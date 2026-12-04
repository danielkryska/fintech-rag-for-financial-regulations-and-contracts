"""Copies a failed raw object into the quarantine bucket with its reason.

The copy and the ``reason.json`` write are overwrites, so a redelivery repairs a
half-finished quarantine instead of duplicating it. A missing source object is
not an error: the reason is still recorded so the records administrator can see
why the version stopped.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.orchestrator.models import DocumentInfo
from rag.orchestrator.repositories.iso_time import to_iso

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
_REASON_FILE = "reason.json"


class QuarantineRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        *,
        raw_bucket: str,
        quarantine_bucket: str,
    ) -> None:
        self._session = session
        self._raw_bucket = raw_bucket
        self._quarantine_bucket = quarantine_bucket

    async def store(
        self,
        document: DocumentInfo,
        *,
        reason_code: str,
        at: datetime,
    ) -> None:
        prefix = f"quarantine/{document.tenant}/{document.doc_id}/{document.version}"
        await self._copy(document.object_key, f"{prefix}/{document.filename}")
        reason = {
            "docId": document.doc_id,
            "version": document.version,
            "reasonCode": reason_code,
            "quarantinedAt": to_iso(at),
        }
        await self._put_reason(f"{prefix}/{_REASON_FILE}", reason)

    async def _copy(self, source_key: str, destination_key: str) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.copy_object(
                    Bucket=self._quarantine_bucket,
                    Key=destination_key,
                    CopySource={"Bucket": self._raw_bucket, "Key": source_key},
                    MetadataDirective="COPY",
                )
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                return
            raise _store_unavailable(exc) from exc

    async def _put_reason(self, key: str, reason: dict[str, Any]) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._quarantine_bucket,
                    Key=key,
                    Body=json.dumps(reason, separators=(",", ":")).encode("utf-8"),
                    ContentType="application/json",
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))


def _store_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the quarantine store is unavailable",
        cause=exc,
    )
