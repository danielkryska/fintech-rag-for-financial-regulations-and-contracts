"""The authorizer result cache is bounded, TTL-driven, and clock-injectable."""

from __future__ import annotations

from rag.authorizer.cache import ResultCache
from rag.authorizer.models import AuthorizedCaller

CALLER = AuthorizedCaller(
    user_id="u-1042",
    tenant="acme",
    groups=("/acme/geneva",),
    roles=("user",),
    scope="openid profile",
    azp="rag-web",
)
OTHER_CALLER = AuthorizedCaller(
    user_id="u-2042",
    tenant="acme",
    groups=("/acme/zurich",),
    roles=("user",),
    scope="openid",
    azp="rag-web",
)


class FakeClock:
    """A monotonic clock the test advances explicitly."""

    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_returns_the_cached_value_within_the_ttl() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    cache.put("key", CALLER)

    assert cache.get("key") == CALLER


def test_returns_none_for_an_unknown_key() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    assert cache.get("missing") is None


def test_entry_expires_after_the_default_ttl() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, clock=clock)
    cache.put("key", CALLER)

    clock.advance(59.9)
    assert cache.get("key") == CALLER
    clock.advance(0.2)
    assert cache.get("key") is None


def test_explicit_ttl_caps_the_entry_lifetime() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, clock=clock)
    cache.put("key", CALLER, ttl_seconds=5)

    clock.advance(5.1)

    assert cache.get("key") is None


def test_zero_or_negative_ttl_is_never_stored() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    cache.put("zero", CALLER, ttl_seconds=0)
    cache.put("negative", CALLER, ttl_seconds=-1)

    assert cache.get("zero") is None
    assert cache.get("negative") is None


def test_cache_is_bounded_and_evicts_the_oldest_entry() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, max_entries=2, clock=clock)

    cache.put("a", CALLER)
    cache.put("b", OTHER_CALLER)
    cache.put("c", CALLER)

    assert cache.get("a") is None
    assert cache.get("b") == OTHER_CALLER
    assert cache.get("c") == CALLER


def test_reading_an_entry_refreshes_its_recency() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, max_entries=2, clock=clock)
    cache.put("a", CALLER)
    cache.put("b", OTHER_CALLER)

    assert cache.get("a") == CALLER
    cache.put("c", CALLER)

    assert cache.get("a") == CALLER
    assert cache.get("b") is None
    assert cache.get("c") == CALLER
