"""Read the processed manifest from the WORM processed store."""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError
from pydantic import ValidationError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import Manifest

_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


class ManifestRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str) -> None:
        self._session = session
        self._bucket = bucket

    async def get(self, manifest_key: str) -> Manifest:
        try:
            async with self._session.client("s3") as client:
                response: dict[str, Any] = await client.get_object(
                    Bucket=self._bucket,
                    Key=manifest_key,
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
                    "the manifest does not exist",
                    cause=exc,
                ) from exc
            raise _store_unavailable(exc) from exc
        try:
            return Manifest.model_validate_json(data)
        except ValidationError as exc:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the manifest is unreadable",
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
