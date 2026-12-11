"""Valkey Streams producer for the answer events.

One stream per message id, ``MAXLEN ~ 2000``; the stream TTL is set after the
final event. The cancel key is read, never written, by the answer worker.

A ``redis.asyncio`` client is bound to the event loop that first uses it, and
the Lambda entry point runs ``asyncio.run`` per invocation, so the client is
created lazily for each running loop instead of once at app construction.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import redis.asyncio as redis_async
from redis.exceptions import RedisError

from rag.commons.errors import ErrorCode, TransientError
from rag.contracts.dtos import StreamEvent

ANSWER_STREAM_PREFIX = "answer:"
CANCEL_KEY_PREFIX = "cancel:"

ClientFactory = Callable[[], Any]


class AnswerStreamRepository:
    def __init__(
        self,
        url: str,
        *,
        maxlen: int,
        stream_ttl_seconds: int,
        client: Any | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._url = url
        self._maxlen = maxlen
        self._stream_ttl_seconds = stream_ttl_seconds
        self._injected = client
        self._client: Any | None = client
        self._factory = client_factory or self._default_client
        self._loop: asyncio.AbstractEventLoop | None = None

    def _default_client(self) -> Any:
        return redis_async.from_url(  # type: ignore[no-untyped-call]
            self._url,
            decode_responses=True,
        )

    def _client_for_loop(self) -> Any:
        if self._injected is not None:
            return self._injected
        loop = asyncio.get_running_loop()
        if self._client is None or self._loop is not loop:
            self._client = self._factory()
            self._loop = loop
        return self._client

    async def xadd(self, event: StreamEvent) -> str:
        try:
            entry_id = await self._client_for_loop().xadd(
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
            return bool(await self._client_for_loop().exists(_cancel_key(msg_id)))
        except RedisError as exc:
            raise _stream_unavailable(exc) from exc

    async def expire(self, msg_id: str) -> None:
        try:
            await self._client_for_loop().expire(
                _stream_key(msg_id),
                self._stream_ttl_seconds,
            )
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
