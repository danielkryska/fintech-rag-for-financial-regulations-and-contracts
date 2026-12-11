"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class StreamOutcome(StrEnum):
    """Final outcome reported on a final stream event."""

    answered = "answered"
    retrievalOnly = "retrievalOnly"
    insufficientContext = "insufficientContext"
    cancelled = "cancelled"
    denied = "denied"
    failed = "failed"
