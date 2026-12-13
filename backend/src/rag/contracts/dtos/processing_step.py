"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class ProcessingStep(StrEnum):
    REGISTER = "REGISTER"
    EXTRACT = "EXTRACT"
    REDACT = "REDACT"
    PROMOTE = "PROMOTE"
