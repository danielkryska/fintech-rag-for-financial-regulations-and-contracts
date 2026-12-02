"""Query-time entitlement resolution, fail-closed and cached for at most 60 s.

The signed ``groups``/``roles`` claims forwarded by the authorizer are never used
for an access decision. The resolver reads the caller's directory record on a
cache miss, derives the tenant from the directory group paths, and returns
:class:`~rag.commons.auth.Entitlements`. Any failure or an empty group set is a
closed door (ADR-0011, FR-04).
"""

from __future__ import annotations

from collections.abc import Iterable

from rag.commons.auth import Entitlements
from rag.commons.errors import AppError, ErrorCode, PermanentError
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.directory import DirectoryRepository


class EntitlementResolver:
    """Resolves a caller's entitlements from the directory at query time."""

    def __init__(
        self,
        directory: DirectoryRepository,
        *,
        cache: EntitlementCache | None = None,
    ) -> None:
        self._directory = directory
        self._cache = cache or EntitlementCache()

    async def resolve(self, user_id: str) -> Entitlements:
        """Resolve entitlements or fail closed."""
        if not user_id:
            raise PermanentError(ErrorCode.ENTITLEMENT_MISSING, "the caller is not identified")
        cached = self._cache.get(user_id)
        if cached is not None:
            return cached
        try:
            user = await self._directory.fetch(user_id)
        except AppError as exc:
            raise PermanentError(
                ErrorCode.ENTITLEMENT_MISSING,
                "entitlements are unavailable",
                cause=exc,
            ) from exc
        except Exception as exc:  # any directory failure is a closed door
            raise PermanentError(
                ErrorCode.ENTITLEMENT_MISSING,
                "entitlements are unavailable",
                cause=exc,
            ) from exc
        if user is None:
            raise PermanentError(
                ErrorCode.ENTITLEMENT_MISSING,
                "the caller is not in the directory",
            )
        tenant = derive_tenant(user.groups)
        if tenant is None:
            raise PermanentError(
                ErrorCode.ENTITLEMENT_MISSING,
                "the caller has no unambiguous tenant",
            )
        entitlements = Entitlements(
            user_id=user_id,
            tenant=tenant,
            roles=frozenset(user.roles),
            groups=frozenset(user.groups),
        )
        self._cache.put(user_id, entitlements)
        return entitlements


def derive_tenant(groups: Iterable[str]) -> str | None:
    """Derive the tenant from group paths; ambiguous or empty means no tenant.

    ``/acme/geneva`` and ``/acme/zurich`` both derive ``acme``; a caller carrying
    groups for two different tenants resolves to no tenant and is denied.
    """
    tenants: set[str] = set()
    for group in groups:
        parts = [part for part in group.split("/") if part]
        if parts:
            tenants.add(parts[0])
    if len(tenants) != 1:
        return None
    return next(iter(tenants))


def require_entitled_groups(entitlements: Entitlements) -> None:
    """Fail closed when the directory returned no groups."""
    if not entitlements.groups:
        raise PermanentError(ErrorCode.ENTITLEMENT_MISSING, "the caller has no entitlements")
