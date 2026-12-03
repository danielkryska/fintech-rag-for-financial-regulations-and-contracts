"""The in-process authorizer result cache.

The cache stores allow decisions for at most 60 s, keyed by a SHA-256 digest of
the method ARN and token. The clear token is never retained. The service caps an
entry's lifetime by the token's own expiry, so a cached allow can never outlive
the token. The cache is bounded and safe across warm Lambda invocations.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from rag.authorizer.models import AuthorizedCaller

DEFAULT_TTL_SECONDS = 60.0
DEFAULT_MAX_ENTRIES = 1024


@dataclass(frozen=True, slots=True)
class _Entry:
    caller: AuthorizedCaller
    expires_at: float


class ResultCache:
    """A bounded LRU cache of allow decisions with a monotonic-deadline TTL."""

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
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> AuthorizedCaller | None:
        """Return a live entry and refresh its recency, or ``None``."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._clock() >= entry.expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry.caller

    def put(
        self,
        key: str,
        caller: AuthorizedCaller,
        *,
        ttl_seconds: float | None = None,
    ) -> None:
        """Store an allow decision; a non-positive TTL is not cached."""
        ttl = self._ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl <= 0:
            return
        with self._lock:
            self._entries[key] = _Entry(caller=caller, expires_at=self._clock() + ttl)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
