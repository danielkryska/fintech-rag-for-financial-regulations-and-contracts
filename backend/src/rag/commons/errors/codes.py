from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - error code, not a credential
    FORBIDDEN = "FORBIDDEN"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    ENTITLEMENT_MISSING = "ENTITLEMENT_MISSING"
    CONFIGURATION = "CONFIGURATION"
    NOT_READY = "NOT_READY"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    THROTTLED = "THROTTLED"
    INTERNAL = "INTERNAL"


TRANSIENT_CODES: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.NOT_READY,
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        ErrorCode.TIMEOUT,
        ErrorCode.THROTTLED,
        ErrorCode.INTERNAL,
    }
)

TRANSIENT_BACKOFF_SECONDS: tuple[int, int, int] = (30, 120, 600)
