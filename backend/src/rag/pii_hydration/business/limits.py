"""Defensive intake limits for a hydration message.

The BFF contract already enforces these bounds; the worker re-checks them so a
direct producer cannot push an oversized question or chat context into the
detection and model path.
"""

from __future__ import annotations

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import QueryMessage

MAX_QUESTION_CHARS = 2_000
MAX_CHAT_TURNS = 6


def validate_limits(job: QueryMessage) -> None:
    if not 1 <= len(job.question) <= MAX_QUESTION_CHARS:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the question is out of bounds")
    if len(job.chatContext) > MAX_CHAT_TURNS:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the chat context is too long")
