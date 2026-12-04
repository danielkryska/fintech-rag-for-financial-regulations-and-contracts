"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class ProcessingStep(StrEnum):
    """Ordered processing steps of the ingestion pipeline."""

    REGISTER = "REGISTER"
    EXTRACT = "EXTRACT"
    REDACT = "REDACT"
    PROMOTE = "PROMOTE"
