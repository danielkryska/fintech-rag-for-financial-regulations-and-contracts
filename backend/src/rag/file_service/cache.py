"""The bounded, short-lived entitlement cache (ADR-0011, at most 60 s).

The cache stores directory-resolved entitlements, never signed token claims. It
is bounded and safe across warm Lambda invocations. A resolution failure is not
cached, so the next request tries the directory again and still fails closed.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from rag.commons.auth import Entitlements

DEFAULT_TTL_SECONDS = 60.0
DEFAULT_MAX_ENTRIES = 1024
MAX_TTL_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class _Entry:
    entitlements: Entitlements
    expires_at: float


class EntitlementCache:
    """A bounded LRU cache of directory-resolved entitlements."""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._ttl_seconds = min(max(ttl_seconds, 0.0), MAX_TTL_SECONDS)
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Entitlements | None:
        """Return a live entry and refresh its recency, or ``None``."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._clock() >= entry.expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry.entitlements

    def put(
        self,
        key: str,
        entitlements: Entitlements,
        *,
        ttl_seconds: float | None = None,
    ) -> None:
        """Store entitlements; a non-positive TTL is not cached."""
        ttl = self._ttl_seconds if ttl_seconds is None else ttl_seconds
        ttl = min(ttl, MAX_TTL_SECONDS)
        if ttl <= 0:
            return
        with self._lock:
            self._entries[key] = _Entry(
                entitlements=entitlements,
                expires_at=self._clock() + ttl,
            )
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
