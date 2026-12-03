"""Verified token claims and the entitlements they carry."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from rag.commons.errors import ErrorCode, PermanentError


def _as_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(str(item) for item in value)
    return (str(value),)


class Entitlements(BaseModel):
    """What a caller may access. An empty group set means no access."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: str
    tenant: str
    roles: frozenset[str] = frozenset()
    groups: frozenset[str] = frozenset()

    def has_role(self, role: str) -> bool:
        """Return whether the caller holds ``role``."""
        return role in self.roles

    def can_access(self, acl_groups: Iterable[str]) -> bool:
        """Fail-closed ACL check: no groups or no ACL means no access."""
        if not self.groups:
            return False
        return bool(self.groups.intersection(acl_groups))


class Claims(BaseModel):
    """The verified claims used downstream.

    Unknown JWT claims are kept (``extra="allow"``) so a worker can read a new
    claim without a contract change; the typed fields are the ones the platform
    relies on.
    """

    model_config = ConfigDict(frozen=True, extra="allow", populate_by_name=True)

    sub: str
    iss: str
    aud: tuple[str, ...]
    exp: int
    nbf: int
    azp: str
    iat: int | None = None
    tenant: str | None = None
    roles: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    scope: str = ""

    @field_validator("aud", mode="before")
    @classmethod
    def _normalise_aud(cls, value: Any) -> tuple[str, ...]:
        return _as_tuple(value)

    @field_validator("roles", "groups", mode="before")
    @classmethod
    def _normalise_claims(cls, value: Any) -> tuple[str, ...]:
        return _as_tuple(value)

    @field_validator("scope", mode="before")
    @classmethod
    def _normalise_scope(cls, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, (list, tuple, set, frozenset)):
            return " ".join(str(item) for item in value)
        return str(value)

    @property
    def scopes(self) -> frozenset[str]:
        """The space-delimited ``scope`` claim as a set."""
        return frozenset(self.scope.split())

    def has_role(self, role: str) -> bool:
        """Return whether the token carries ``role``."""
        return role in self.roles

    def has_scope(self, scope: str) -> bool:
        """Return whether the token carries ``scope``."""
        return scope in self.scopes

    def entitlements(self) -> Entitlements:
        """Build the entitlement view, failing closed when the tenant is missing."""
        if not self.tenant:
            raise PermanentError(
                ErrorCode.ENTITLEMENT_MISSING,
                "token has no tenant entitlement",
            )
        return Entitlements(
            user_id=self.sub,
            tenant=self.tenant,
            roles=frozenset(self.roles),
            groups=frozenset(self.groups),
        )
