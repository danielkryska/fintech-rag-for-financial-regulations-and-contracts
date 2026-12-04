"""S3 writer for the extract prefix of the temporary chunk bucket.

The key convention is fixed by the pipeline: ``extract/<docId>/<version>/chunks.json``.
Overwriting with the same bytes makes a redelivery a no-op.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
CONTENT_TYPE_JSON = "application/json"


class ExtractStoreRepository:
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
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the extract store is unavailable",
                cause=exc,
            ) from exc
        return True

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
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the extract store is unavailable",
                cause=exc,
            ) from exc


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))
