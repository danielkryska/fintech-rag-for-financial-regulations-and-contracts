"""Business types: the authenticated caller and the authorizer decision.

The caller carries the signed claims unmodified. The authorizer makes no
entitlement decision; downstream services resolve entitlements at query time.
"""

from __future__ import annotations

from dataclasses import dataclass

from rag.commons.errors import ErrorCode


@dataclass(frozen=True, slots=True)
class AuthorizedCaller:
    """The identity fields forwarded to API Gateway authorizer context."""

    user_id: str
    tenant: str
    groups: tuple[str, ...]
    roles: tuple[str, ...]
    scope: str
    azp: str


@dataclass(frozen=True, slots=True)
class Decision:
    """Allow when ``caller`` is present; otherwise deny with a log-safe reason."""

    caller: AuthorizedCaller | None = None
    reason: ErrorCode | None = None

    @property
    def allowed(self) -> bool:
        """Whether the caller authenticated successfully."""
        return self.caller is not None
