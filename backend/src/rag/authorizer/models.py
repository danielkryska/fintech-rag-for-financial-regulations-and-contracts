from __future__ import annotations

from dataclasses import dataclass

from rag.commons.errors import ErrorCode


@dataclass(frozen=True, slots=True)
class AuthorizedCaller:
    user_id: str
    tenant: str
    groups: tuple[str, ...]
    roles: tuple[str, ...]
    scope: str
    azp: str


@dataclass(frozen=True, slots=True)
class Decision:
    caller: AuthorizedCaller | None = None
    reason: ErrorCode | None = None

    @property
    def allowed(self) -> bool:
        return self.caller is not None
