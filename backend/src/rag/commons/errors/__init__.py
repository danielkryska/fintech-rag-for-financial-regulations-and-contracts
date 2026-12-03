"""Application errors: stable codes and permanent/transient handling."""

from __future__ import annotations

from rag.commons.errors.app_error import AppError, PermanentError, TransientError
from rag.commons.errors.codes import TRANSIENT_BACKOFF_SECONDS, TRANSIENT_CODES, ErrorCode
from rag.commons.errors.handler import visibility_timeout_for

__all__ = [
    "TRANSIENT_BACKOFF_SECONDS",
    "TRANSIENT_CODES",
    "AppError",
    "ErrorCode",
    "PermanentError",
    "TransientError",
    "visibility_timeout_for",
]
