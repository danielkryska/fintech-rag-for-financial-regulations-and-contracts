"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class StreamOutcome(StrEnum):
    answered = "answered"
    retrievalOnly = "retrievalOnly"
    insufficientContext = "insufficientContext"
    cancelled = "cancelled"
    denied = "denied"
    failed = "failed"
