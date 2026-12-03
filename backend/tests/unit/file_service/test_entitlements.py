"""Query-time entitlement resolution: directory-driven, cached, fail-closed."""

from __future__ import annotations

import asyncio

import pytest
from fakes import FakeDirectory, FakeMonotonic, make_entitlements

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.file_service.business.entitlement import (
    EntitlementResolver,
    derive_tenant,
    require_entitled_groups,
)
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.directory import DirectoryUser


def _user(*groups: str, roles: tuple[str, ...] = ("user",)) -> DirectoryUser:
    return DirectoryUser(user_id="u-1", groups=groups, roles=roles)


def test_resolve_reads_the_directory_not_the_token() -> None:
    directory = FakeDirectory({"u-1": _user("/acme/geneva", roles=("user", "records-admin"))})
    resolver = EntitlementResolver(directory, cache=EntitlementCache())

    entitlements = asyncio_run(resolver.resolve("u-1"))

    assert entitlements.tenant == "acme"
    assert entitlements.groups == frozenset({"/acme/geneva"})
    assert entitlements.roles == frozenset({"user", "records-admin"})


def test_resolve_is_cached_for_at_most_60_seconds() -> None:
    clock = FakeMonotonic()
    directory = FakeDirectory({"u-1": _user("/acme/geneva")})
    resolver = EntitlementResolver(
        directory,
        cache=EntitlementCache(ttl_seconds=60, clock=clock),
    )

    asyncio_run(resolver.resolve("u-1"))
    asyncio_run(resolver.resolve("u-1"))
    assert directory.calls == 1

    clock.advance(60.1)
    asyncio_run(resolver.resolve("u-1"))
    assert directory.calls == 2


def test_a_revoked_entitlement_takes_effect_after_the_cache_lapses() -> None:
    clock = FakeMonotonic()
    directory = FakeDirectory({"u-1": _user("/acme/geneva")})
    resolver = EntitlementResolver(
        directory,
        cache=EntitlementCache(ttl_seconds=60, clock=clock),
    )

    first = asyncio_run(resolver.resolve("u-1"))
    assert first.groups == frozenset({"/acme/geneva"})

    directory.users["u-1"] = _user()  # the directory revokes every group

    clock.advance(59.9)
    still_cached = asyncio_run(resolver.resolve("u-1"))
    assert still_cached.groups == frozenset({"/acme/geneva"})
    assert directory.calls == 1

    clock.advance(0.2)
    with pytest.raises(PermanentError) as caught:
        asyncio_run(resolver.resolve("u-1"))

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING
    assert directory.calls == 2


def test_resolve_never_caches_a_failure() -> None:
    directory = FakeDirectory(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))
    resolver = EntitlementResolver(directory, cache=EntitlementCache())

    with pytest.raises(PermanentError) as caught:
        asyncio_run(resolver.resolve("u-1"))
    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING

    directory.error = None
    directory.users["u-1"] = _user("/acme/geneva")
    entitlements = asyncio_run(resolver.resolve("u-1"))
    assert entitlements.tenant == "acme"


def test_resolve_fails_closed_for_an_unknown_caller() -> None:
    resolver = EntitlementResolver(FakeDirectory(), cache=EntitlementCache())

    with pytest.raises(PermanentError) as caught:
        asyncio_run(resolver.resolve("u-unknown"))

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING


def test_resolve_fails_closed_for_a_caller_without_groups() -> None:
    resolver = EntitlementResolver(
        FakeDirectory({"u-1": _user()}),
        cache=EntitlementCache(),
    )

    with pytest.raises(PermanentError) as caught:
        asyncio_run(resolver.resolve("u-1"))

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING


def test_resolve_fails_closed_when_the_tenant_is_ambiguous() -> None:
    resolver = EntitlementResolver(
        FakeDirectory({"u-1": _user("/acme/geneva", "/other/zurich")}),
        cache=EntitlementCache(),
    )

    with pytest.raises(PermanentError) as caught:
        asyncio_run(resolver.resolve("u-1"))

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING


def test_derive_tenant_uses_the_first_group_segment() -> None:
    assert derive_tenant(["/acme/geneva", "/acme/zurich"]) == "acme"
    assert derive_tenant(["/acme"]) == "acme"
    assert derive_tenant([]) is None
    assert derive_tenant(["/a/x", "/b/y"]) is None


def test_require_entitled_groups_denies_an_empty_set() -> None:
    with pytest.raises(PermanentError) as caught:
        require_entitled_groups(make_entitlements(groups=frozenset()))

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING


def asyncio_run(coroutine):
    return asyncio.run(coroutine)
