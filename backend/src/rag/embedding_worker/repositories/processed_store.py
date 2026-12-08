"""Read the redacted chunk document from the WORM processed store.

A missing or unreadable chunk file is permanent: redelivery cannot repair it.
Only the job's child chunks are selected, and only their redacted text is used.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError
from pydantic import ValidationError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.embedding_worker.models import ChunkDocument

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


class ProcessedChunksRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def get_chunks(self, chunks_key: str) -> ChunkDocument:
        try:
            async with self._session.client("s3") as client:
                response: dict[str, Any] = await client.get_object(
                    Bucket=self._bucket,
                    Key=chunks_key,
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
                    "the chunk document does not exist",
                    cause=exc,
                ) from exc
            raise _store_unavailable(exc) from exc
        try:
            return ChunkDocument.model_validate_json(data)
        except ValidationError as exc:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the chunk document is unreadable",
                cause=exc,
            ) from exc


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
