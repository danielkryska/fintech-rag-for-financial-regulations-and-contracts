"""Error codes shared by every worker.

Codes are grouped by handling: permanent codes are acknowledged and not retried,
transient codes are retried with the worker's backoff. ETL reason codes such as
``UNSUPPORTED_FORMAT_V1`` are contract values, not ``AppError`` codes.
"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """A stable, log-safe error code."""

    INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - error code, not a credential
    FORBIDDEN = "FORBIDDEN"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    ENTITLEMENT_MISSING = "ENTITLEMENT_MISSING"
    CONFIGURATION = "CONFIGURATION"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    THROTTLED = "THROTTLED"
    INTERNAL = "INTERNAL"


TRANSIENT_CODES: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        ErrorCode.TIMEOUT,
        ErrorCode.THROTTLED,
        ErrorCode.INTERNAL,
    }
)

#: Backoff applied by the queue handler, matching the Level 3 drawings:
#: first receive 30 s, second 2 min, later receives 10 min.
TRANSIENT_BACKOFF_SECONDS: tuple[int, int, int] = (30, 120, 600)
