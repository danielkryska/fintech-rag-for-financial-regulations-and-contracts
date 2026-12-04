"""S3 reader for the original raw upload.

The worker reads the object registration verified; it never copies or rewrites
it. A missing object is permanent, any other client failure is transient.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


class RawDocumentsRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def get(self, object_key: str) -> bytes:
        try:
            async with self._session.client("s3") as client:
                response: dict[str, Any] = await client.get_object(
                    Bucket=self._bucket,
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
                    "the raw object does not exist",
                    cause=exc,
                ) from exc
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the raw object store is unavailable",
                cause=exc,
            ) from exc
        return data


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))
