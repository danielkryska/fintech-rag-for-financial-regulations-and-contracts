"""Read-only access to the content-hash embedding cache in ``rag-chunks``.

The index writer never writes the cache (ADR-0024). It reads the vector the
embedding worker stored as little-endian float32 binary.
"""

from __future__ import annotations

import struct
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

CACHE_PREFIX = "EMB#"
VECTOR_ATTRIBUTE = "vector"
PK_ATTRIBUTE = "PK"


def cache_key(embedding_model: str, content_hash: str) -> str:
    return f"{CACHE_PREFIX}{embedding_model}#{content_hash}"


def unpack_vector(data: bytes) -> tuple[float, ...]:
    if len(data) % 4:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the cached vector has an invalid length",
        )
    return tuple(struct.unpack(f"<{len(data) // 4}f", data))


class EmbeddingVectorCacheRepository:
    def __init__(self, session: AwsSessionFactory, table_name: str) -> None:
        self._session = session
        self._table_name = table_name

    async def get(self, embedding_model: str, content_hash: str) -> tuple[float, ...] | None:
        key = cache_key(embedding_model, content_hash)
        try:
            async with self._session.client("dynamodb") as client:
                response: dict[str, Any] = await client.get_item(
                    TableName=self._table_name,
                    Key={PK_ATTRIBUTE: {"S": key}},
                    ConsistentRead=True,
                )
        except ClientError as exc:
            raise _store_unavailable(exc) from exc
        item = response.get("Item")
        if not item:
            return None
        try:
            binary = item[VECTOR_ATTRIBUTE]["B"]
        except (KeyError, TypeError) as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the cached vector item is malformed",
                cause=exc,
            ) from exc
        return unpack_vector(bytes(binary))


def _store_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the embedding cache is unavailable",
        cause=exc,
    )
