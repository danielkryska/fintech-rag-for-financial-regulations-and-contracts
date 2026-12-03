"""The authorizer result cache is bounded, TTL-driven, clock-injectable, and a decorator."""

from __future__ import annotations

from rag.authorizer.cache import CacheWrite, ResultCache
from rag.authorizer.models import AuthorizedCaller, Decision
from rag.commons.errors import ErrorCode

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
DECISION = Decision(caller=CALLER)
OTHER_DECISION = Decision(caller=OTHER_CALLER)
DENIAL = Decision(reason=ErrorCode.INVALID_TOKEN)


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

    cache.put("key", DECISION)

    assert cache.get("key") == DECISION


def test_returns_none_for_an_unknown_key() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    assert cache.get("missing") is None


def test_entry_expires_after_the_default_ttl() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, clock=clock)
    cache.put("key", DECISION)

    clock.advance(59.9)
    assert cache.get("key") == DECISION
    clock.advance(0.2)
    assert cache.get("key") is None


def test_explicit_ttl_caps_the_entry_lifetime() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, clock=clock)
    cache.put("key", DECISION, ttl_seconds=5)

    clock.advance(5.1)

    assert cache.get("key") is None


def test_zero_or_negative_ttl_is_never_stored() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    cache.put("zero", DECISION, ttl_seconds=0)
    cache.put("negative", DECISION, ttl_seconds=-1)

    assert cache.get("zero") is None
    assert cache.get("negative") is None


def test_cache_is_bounded_and_evicts_the_oldest_entry() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, max_entries=2, clock=clock)

    cache.put("a", DECISION)
    cache.put("b", OTHER_DECISION)
    cache.put("c", DECISION)

    assert cache.get("a") is None
    assert cache.get("b") == OTHER_DECISION
    assert cache.get("c") == DECISION


def test_reading_an_entry_refreshes_its_recency() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, max_entries=2, clock=clock)
    cache.put("a", DECISION)
    cache.put("b", OTHER_DECISION)

    assert cache.get("a") == DECISION
    cache.put("c", DECISION)

    assert cache.get("a") == DECISION
    assert cache.get("b") is None
    assert cache.get("c") == DECISION


def test_decorator_returns_a_hit_without_calling_the_function_again() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())
    calls: list[tuple[str, str]] = []

    @cache.cached_decision(key=lambda token, method_arn: f"{token}:{method_arn}")
    def decide(token: str, method_arn: str) -> Decision | CacheWrite[Decision]:
        calls.append((token, method_arn))
        return CacheWrite(value=DECISION, ttl_seconds=60)

    assert decide("t1", "GET /documents") == DECISION
    assert decide("t1", "GET /documents") == DECISION
    assert calls == [("t1", "GET /documents")]


def test_decorator_honours_the_per_entry_ttl_it_is_given() -> None:
    clock = FakeClock()
    cache = ResultCache(ttl_seconds=60, clock=clock)

    @cache.cached_decision(key=lambda token, method_arn: token)
    def decide(token: str, method_arn: str) -> Decision | CacheWrite[Decision]:
        return CacheWrite(value=DECISION, ttl_seconds=5)

    decide("t1", "GET /documents")
    clock.advance(5.1)

    assert cache.get("t1") is None


def test_decorator_never_caches_a_plain_result() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    @cache.cached_decision(key=lambda token, method_arn: token)
    def decide(token: str, method_arn: str) -> Decision | CacheWrite[Decision]:
        return DENIAL

    assert decide("t1", "GET /documents") is DENIAL
    assert cache.get("t1") is None


def test_decorator_separates_entries_by_key() -> None:
    cache = ResultCache(ttl_seconds=60, clock=FakeClock())

    @cache.cached_decision(key=lambda token, method_arn: f"{token}:{method_arn}")
    def decide(token: str, method_arn: str) -> Decision | CacheWrite[Decision]:
        return CacheWrite(value=DECISION, ttl_seconds=60)

    decide("t1", "GET /documents")
    decide("t2", "GET /documents")

    assert cache.get("t1:GET /documents") == DECISION
    assert cache.get("t2:GET /documents") == DECISION
