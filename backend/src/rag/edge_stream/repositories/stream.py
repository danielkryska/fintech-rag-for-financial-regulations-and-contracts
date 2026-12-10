"""Valkey Streams reader and cancel-key writer for the edge."""

from __future__ import annotations

from typing import Any

import redis.asyncio as redis_async
from redis.exceptions import RedisError

from rag.commons.errors import ErrorCode, TransientError

ANSWER_STREAM_PREFIX = "answer:"
CANCEL_KEY_PREFIX = "cancel:"


class EdgeStreamRepository:
    def __init__(self, url: str, *, client: Any | None = None) -> None:
        self._client = client or redis_async.from_url(  # type: ignore[no-untyped-call]
            url,
            decode_responses=True,
        )

    async def ping(self) -> None:
        try:
            await self._client.ping()
        except RedisError as exc:
            raise _stream_unavailable(exc) from exc

    async def read(
        self,
        msg_id: str,
        last_id: str,
        *,
        block_ms: int,
    ) -> list[tuple[str, str]]:
        try:
            result = await self._client.xread(
                {_stream_key(msg_id): last_id},
                count=100,
                block=block_ms,
            )
        except RedisError as exc:
            raise _stream_unavailable(exc) from exc
        if not result:
            return []
        entries: list[tuple[str, str]] = []
        for _name, raw_entries in result:
            for entry_id, fields in raw_entries:
                data = fields.get("data") if isinstance(fields, dict) else None
                if isinstance(data, str):
                    entries.append((str(entry_id), data))
        return entries

    async def set_cancel(self, msg_id: str, ttl_seconds: int) -> None:
        try:
            await self._client.set(_cancel_key(msg_id), "1", ex=ttl_seconds)
        except RedisError as exc:
            raise _stream_unavailable(exc) from exc


def _stream_key(msg_id: str) -> str:
    return f"{ANSWER_STREAM_PREFIX}{msg_id}"


def _cancel_key(msg_id: str) -> str:
    return f"{CANCEL_KEY_PREFIX}{msg_id}"


def _stream_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the answer stream is unavailable",
        cause=cause,
    )
