"""AppError classification drives permanent versus transient message handling."""

from __future__ import annotations

import pytest

from rag.commons.errors import (
    TRANSIENT_BACKOFF_SECONDS,
    AppError,
    ErrorCode,
    PermanentError,
    TransientError,
    visibility_timeout_for,
)


def test_permanent_codes_are_not_transient() -> None:
    for code in (
        ErrorCode.INVALID_TOKEN,
        ErrorCode.FORBIDDEN,
        ErrorCode.VALIDATION_FAILED,
        ErrorCode.NOT_FOUND,
        ErrorCode.CONFLICT,
        ErrorCode.ENTITLEMENT_MISSING,
        ErrorCode.CONFIGURATION,
    ):
        error = AppError(code, "failed")

        assert error.is_transient is False
        assert error.is_permanent is True


def test_transient_codes_are_retryable() -> None:
    for code in (
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        ErrorCode.TIMEOUT,
        ErrorCode.THROTTLED,
        ErrorCode.INTERNAL,
    ):
        error = AppError(code, "failed")

        assert error.is_transient is True
        assert error.is_permanent is False


def test_permanent_error_rejects_transient_code() -> None:
    with pytest.raises(ValueError):
        PermanentError(ErrorCode.TIMEOUT, "wrong subclass")


def test_transient_error_rejects_permanent_code() -> None:
    with pytest.raises(ValueError):
        TransientError(ErrorCode.INVALID_TOKEN, "wrong subclass")


def test_visibility_timeout_for_permanent_error_is_zero() -> None:
    error = PermanentError(ErrorCode.VALIDATION_FAILED, "bad body")

    assert visibility_timeout_for(error, receive_count=1) == 0


def test_visibility_timeout_for_transient_error_backs_off() -> None:
    error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "store is down")

    assert visibility_timeout_for(error, receive_count=1) == TRANSIENT_BACKOFF_SECONDS[0]
    assert visibility_timeout_for(error, receive_count=2) == TRANSIENT_BACKOFF_SECONDS[1]
    assert visibility_timeout_for(error, receive_count=3) == TRANSIENT_BACKOFF_SECONDS[2]
    assert visibility_timeout_for(error, receive_count=9) == TRANSIENT_BACKOFF_SECONDS[-1]


def test_visibility_timeout_for_invalid_receive_count() -> None:
    error = TransientError(ErrorCode.TIMEOUT, "timeout")

    assert visibility_timeout_for(error, receive_count=0) == TRANSIENT_BACKOFF_SECONDS[0]


def test_log_fields_carry_only_codes_and_classification() -> None:
    error = TransientError(ErrorCode.THROTTLED, "slow down")

    fields = error.to_log_fields()

    assert fields == {"errorCode": "THROTTLED", "transient": True}


def test_exception_chaining_is_preserved() -> None:
    cause = RuntimeError("socket closed")

    error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "store unavailable", cause=cause)

    assert error.__cause__ is cause
    assert str(error) == "DEPENDENCY_UNAVAILABLE: store unavailable"


def test_error_code_is_a_string_enum() -> None:
    assert ErrorCode.INVALID_TOKEN == "INVALID_TOKEN"
    assert AppError(ErrorCode.INVALID_TOKEN, "bad token").code == "INVALID_TOKEN"
