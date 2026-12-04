"""S3 repository for the private raw-document bucket.

The browser writes the binary directly with a presigned PUT; the binary never
passes through API Gateway or the service. This repository owns the presign, the
``HeadObject`` verification, and the bounded streaming read used by registration.
The bucket configuration
(private, versioned, SSE-KMS, block public access, CORS) is owned by the
infrastructure step; this code assumes that contract.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.file_service.models import CONTENT_TYPE_PDF, RawObjectInfo

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
_MISSING_FIELD_MESSAGE = "the raw object store is unavailable"
_READ_CHUNK_SIZE = 65_536


class RawDocumentsRepository:
    def __init__(
        self,
        session: AwsSessionFactory,
        bucket: str,
        *,
        max_upload_bytes: int,
    ) -> None:
        self._session = session
        self._bucket = bucket
        self._max_upload_bytes = max_upload_bytes

    async def presign_put(
        self,
        *,
        object_key: str,
        sha256: str,
        content_length: int,
        ttl_seconds: int,
    ) -> str:
        params: dict[str, Any] = {
            "Bucket": self._bucket,
            "Key": object_key,
            "ContentType": CONTENT_TYPE_PDF,
            "ContentLength": content_length,
            "Metadata": {"sha256": sha256},
        }
        try:
            async with self._session.client("s3") as client:
                url = await client.generate_presigned_url(
                    "put_object",
                    Params=params,
                    ExpiresIn=ttl_seconds,
                )
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                _MISSING_FIELD_MESSAGE,
                cause=exc,
            ) from exc
        return str(url)

    async def head(self, object_key: str) -> RawObjectInfo | None:
        try:
            async with self._session.client("s3") as client:
                response: dict[str, Any] = await client.head_object(
                    Bucket=self._bucket,
                    Key=object_key,
                )
        except ClientError as exc:
            if _error_code(exc) in _NOT_FOUND_CODES:
                return None
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                _MISSING_FIELD_MESSAGE,
                cause=exc,
            ) from exc
        metadata = response.get("Metadata") or {}
        sha256 = metadata.get("sha256") if isinstance(metadata, dict) else None
        etag = response.get("ETag")
        return RawObjectInfo(
            size_bytes=int(response.get("ContentLength", 0)),
            content_type=str(response.get("ContentType", "")),
            sha256=str(sha256) if sha256 else None,
            etag=str(etag).strip('"') if etag else None,
        )

    async def stream(self, object_key: str) -> AsyncGenerator[bytes, None]:
        """Yield the object in bounded chunks so callers never hold it whole."""
        try:
            async with self._session.client("s3") as client:
                response: dict[str, Any] = await client.get_object(
                    Bucket=self._bucket,
                    Key=object_key,
                )
                body = response["Body"]
                try:
                    while True:
                        chunk: bytes = await body.read(_READ_CHUNK_SIZE)
                        if not chunk:
                            return
                        yield chunk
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
                _MISSING_FIELD_MESSAGE,
                cause=exc,
            ) from exc

    @property
    def max_upload_bytes(self) -> int:
        """The v1 object-size ceiling enforced again at registration."""
        return self._max_upload_bytes


def _error_code(exc: ClientError) -> str:
    response = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))
