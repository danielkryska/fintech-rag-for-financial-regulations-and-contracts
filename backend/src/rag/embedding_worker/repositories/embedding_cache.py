"""Read and write the content-hash embedding cache in ``rag-chunks``.

The embedding worker is the single owner and writer of the cache (ADR-0024).
Cache items are keyed by ``EMB#<embeddingModel>#<contentHash>``; the vector is
stored as little-endian float32 binary. A hit costs no model call, and a write is
idempotent by key so a redelivery can overwrite the same item safely.
"""

from __future__ import annotations

import struct
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError
from rag.embedding_worker.models import CacheEntry

CACHE_PREFIX = "EMB#"
VECTOR_ATTRIBUTE = "vector"
PK_ATTRIBUTE = "PK"


def cache_key(embedding_model: str, content_hash: str) -> str:
    return f"{CACHE_PREFIX}{embedding_model}#{content_hash}"


def pack_vector(vector: tuple[float, ...]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(data: bytes) -> tuple[float, ...]:
    if len(data) % 4:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the cached vector has an invalid length",
        )
    return tuple(struct.unpack(f"<{len(data) // 4}f", data))


class EmbeddingCacheRepository:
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

    async def put(self, entry: CacheEntry) -> None:
        item = {
            PK_ATTRIBUTE: {"S": cache_key(entry.embedding_model, entry.content_hash)},
            "embeddingModel": {"S": entry.embedding_model},
            "contentHash": {"S": entry.content_hash},
            "dimensions": {"N": str(len(entry.vector))},
            VECTOR_ATTRIBUTE: {"B": pack_vector(entry.vector)},
        }
        try:
            async with self._session.client("dynamodb") as client:
                await client.put_item(TableName=self._table_name, Item=item)
        except ClientError as exc:
            raise _store_unavailable(exc) from exc


def _store_unavailable(exc: ClientError) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the embedding cache is unavailable",
        cause=exc,
    )
