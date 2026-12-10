"""Valkey Streams producer for the answer events.

One stream per message id, ``MAXLEN ~ 2000``; the stream TTL is set after the
final event. The cancel key is read, never written, by the answer worker.
"""

from __future__ import annotations

from typing import Any

import redis.asyncio as redis_async
from redis.exceptions import RedisError

from rag.commons.errors import ErrorCode, TransientError
from rag.contracts.dtos import StreamEvent

ANSWER_STREAM_PREFIX = "answer:"
CANCEL_KEY_PREFIX = "cancel:"


class AnswerStreamRepository:
    def __init__(
        self,
        url: str,
        *,
        maxlen: int,
        stream_ttl_seconds: int,
        client: Any | None = None,
    ) -> None:
        self._client = client or redis_async.from_url(  # type: ignore[no-untyped-call]
            url,
            decode_responses=True,
        )
        self._maxlen = maxlen
        self._stream_ttl_seconds = stream_ttl_seconds

    async def xadd(self, event: StreamEvent) -> str:
        try:
            entry_id = await self._client.xadd(
                _stream_key(event.msgId),
                {"data": event.model_dump_json()},
                maxlen=self._maxlen,
                approximate=True,
            )
        except RedisError as exc:
            raise _stream_unavailable(exc) from exc
        return str(entry_id)

    async def is_cancelled(self, msg_id: str) -> bool:
        try:
            return bool(await self._client.exists(_cancel_key(msg_id)))
        except RedisError as exc:
            raise _stream_unavailable(exc) from exc

    async def expire(self, msg_id: str) -> None:
        try:
            await self._client.expire(_stream_key(msg_id), self._stream_ttl_seconds)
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
