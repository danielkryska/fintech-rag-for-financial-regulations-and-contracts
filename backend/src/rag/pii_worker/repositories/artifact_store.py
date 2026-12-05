"""S3 access to the temporary chunk bucket's extract and pii prefixes.

The redaction worker reads ``extract/<docId>/<version>/chunks.json``, rewrites
only the chunk text, and writes ``pii/<docId>/<version>/chunks.json``.
Overwriting the same key with the same body makes a redelivery a no-op.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
CONTENT_TYPE_JSON = "application/json"


class ArtifactStoreRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def exists(self, object_key: str) -> bool:
        try:
            async with self._session.client("s3") as client:
                await client.head_object(Bucket=self._bucket, Key=object_key)
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                return False
            raise _store_unavailable(exc) from exc
        return True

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
                    body.close()
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                raise PermanentError(
                    ErrorCode.NOT_FOUND,
                    "the chunk artifact does not exist",
                    cause=exc,
                ) from exc
            raise _store_unavailable(exc) from exc
        return data

    async def put(self, object_key: str, body: bytes) -> None:
        try:
            async with self._session.client("s3") as client:
                await client.put_object(
                    Bucket=self._bucket,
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
        "the chunk artifact store is unavailable",
        cause=exc,
    )
