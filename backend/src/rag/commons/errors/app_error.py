"""The application error type used by routes, services, and repositories."""

from __future__ import annotations

from typing import Any

from rag.commons.errors.codes import TRANSIENT_CODES, ErrorCode


class AppError(Exception):
    """An expected failure with a stable code and a retry classification.

    The message is for operators and must never contain request payloads, token
    values, or PII. ``to_log_fields`` deliberately exposes only the code and the
    retry class, so a global error handler can log without leaking data.
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        if cause is not None:
            self.__cause__ = cause

    @property
    def is_transient(self) -> bool:
        """Whether the operation may succeed when retried."""
        return self.code in TRANSIENT_CODES

    @property
    def is_permanent(self) -> bool:
        """Whether the operation must not be retried."""
        return not self.is_transient

    def to_log_fields(self) -> dict[str, Any]:
        """Return log-safe fields; never include the message or payload."""
        return {"errorCode": str(self.code), "transient": self.is_transient}

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class PermanentError(AppError):
    """A failure that retrying cannot fix; the message is dropped or acknowledged."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        cause: BaseException | None = None,
    ) -> None:
        if code in TRANSIENT_CODES:
            raise ValueError(f"{code} is a transient code; use TransientError")
        super().__init__(code, message, cause=cause)


class TransientError(AppError):
    """A failure that should be retried with backoff."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        cause: BaseException | None = None,
    ) -> None:
        if code not in TRANSIENT_CODES:
            raise ValueError(f"{code} is a permanent code; use PermanentError")
        super().__init__(code, message, cause=cause)
