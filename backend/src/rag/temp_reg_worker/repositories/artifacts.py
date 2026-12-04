"""S3 access for promotion: read the redacted artifact, write the processed copy.

The processed objects are overwritten with the same bytes on a redelivery, so
the write is idempotent. Reading a missing source object is permanent.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
CONTENT_TYPE_JSON = "application/json"


class ProcessedArtifactRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        *,
        source_bucket: str,
        processed_bucket: str,
    ) -> None:
        self._session = session
        self._source_bucket = source_bucket
        self._processed_bucket = processed_bucket

    async def get_source(self, object_key: str) -> bytes:
        try:
            async with self._session.client("s3") as client:
                response: dict[str, Any] = await client.get_object(
                    Bucket=self._source_bucket,
                    Key=object_key,
                )
                body = response["Body"]
                try:
                    data: bytes = await body.read()
                finally:
                    await body.close()
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                raise PermanentError(
                    ErrorCode.NOT_FOUND,
                    "the redacted artifact does not exist",
                    cause=exc,
                ) from exc
            raise _store_unavailable(exc) from exc
        return data

    async def put_processed(self, object_key: str, body: bytes) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._processed_bucket,
                    Key=object_key,
                    Body=body,
                    ContentType=CONTENT_TYPE_JSON,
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
        "the processed store is unavailable",
        cause=exc,
    )
