"""Read a single secret value from Secrets Manager with a short in-process cache.

The stored value is either a JSON object with an ``api_key`` field or a plain
string. A read failure is transient; the cached value expires after the TTL so a
rotated secret is picked up without a restart.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.aws.session import AwsSessionFactory
from rag.commons.errors import ErrorCode, TransientError

DEFAULT_SECRET_CACHE_SECONDS = 300.0


class SecretValueProvider:
    def __init__(
        self,
        session: AwsSessionFactory,
        secret_arn: str,
        *,
        ttl_seconds: float = DEFAULT_SECRET_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._secret_arn = secret_arn
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._value: str | None = None
        self._loaded = False
        self._expires_at = 0.0

    async def get(self) -> str | None:
        if not self._secret_arn:
            return None
        now = self._clock()
        if self._loaded and now < self._expires_at:
            return self._value
        value = await self._read()
        self._value = value
        self._loaded = True
        self._expires_at = now + self._ttl_seconds
        return value

    async def _read(self) -> str | None:
        try:
            async with self._session.client("secretsmanager") as client:
                response = await client.get_secret_value(SecretId=self._secret_arn)
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the secret store is unavailable",
                cause=exc,
            ) from exc
        except (KeyError, TypeError) as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the secret store returned an unexpected response",
                cause=exc,
            ) from exc
        raw = response.get("SecretString") if isinstance(response, dict) else None
        if not isinstance(raw, str):
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the secret has no string value",
            )
        return _parse(raw)


def _parse(raw: str) -> str | None:
    text = raw.strip()
    if not text:
        return None
    try:
        payload: Any = json.loads(text)
    except ValueError:
        return text
    if isinstance(payload, str):
        return payload or None
    if isinstance(payload, dict):
        value = payload.get("api_key")
        return value if isinstance(value, str) and value else None
    return text


__all__ = ["DEFAULT_SECRET_CACHE_SECONDS", "SecretValueProvider"]
