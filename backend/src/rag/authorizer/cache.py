"""The in-process authorizer result cache.

The cache stores allow decisions for at most 60 s, keyed by a SHA-256 digest of
the method ARN and token. The clear token is never retained. The service caps an
entry's lifetime by the token's own expiry, so a cached allow can never outlive
the token. The cache is bounded and safe across warm Lambda invocations.

Caching is expressed as a decorator over the authorizer's decision function.
``functools.lru_cache`` cannot be used here: it has no TTL and no per-entry
expiry cap, so a cached allow could outlive the token it was derived from.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps

DEFAULT_TTL_SECONDS = 60.0
DEFAULT_MAX_ENTRIES = 1024


@dataclass(frozen=True, slots=True)
class CacheWrite[ValueT]:
    """A value the decorated function wants cached with its own lifetime."""

    value: ValueT
    ttl_seconds: float


@dataclass(frozen=True, slots=True)
class _Entry[ValueT]:
    value: ValueT
    expires_at: float


class ResultCache[ValueT]:
    """A bounded LRU cache of values with a monotonic-deadline TTL."""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[str, _Entry[ValueT]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> ValueT | None:
        """Return a live entry and refresh its recency, or ``None``."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._clock() >= entry.expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry.value

    def put(
        self,
        key: str,
        value: ValueT,
        *,
        ttl_seconds: float | None = None,
    ) -> None:
        """Store a value; a non-positive TTL is not cached."""
        ttl = self._ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl <= 0:
            return
        with self._lock:
            self._entries[key] = _Entry(
                value=value,
                expires_at=self._clock() + ttl,
            )
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def cached_decision(
        self,
        *,
        key: Callable[[str, str], str],
    ) -> Callable[
        [Callable[[str, str], ValueT | CacheWrite[ValueT]]],
        Callable[[str, str], ValueT],
    ]:
        """Decorate a ``(token, method_arn)`` decision function with this cache.

        The decorated function returns either a plain value (never cached, e.g.
        a denial) or :class:`CacheWrite` (cached with the per-entry TTL the
        function computed from the token's own expiry).
        """
        # Deliberately not functools.lru_cache: it has no TTL and no per-entry
        # expiry cap, so a cached allow could outlive the token.

        def decorate(
            func: Callable[[str, str], ValueT | CacheWrite[ValueT]],
        ) -> Callable[[str, str], ValueT]:
            @wraps(func)
            def wrapper(token: str, method_arn: str) -> ValueT:
                cache_key = key(token, method_arn)
                cached = self.get(cache_key)
                if cached is not None:
                    return cached
                result = func(token, method_arn)
                if isinstance(result, CacheWrite):
                    self.put(cache_key, result.value, ttl_seconds=result.ttl_seconds)
                    return result.value
                return result

            return wrapper

        return decorate
