"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class DocumentStatus(StrEnum):
    UPLOADING = "UPLOADING"
    REGISTERED = "REGISTERED"
    EXTRACTING = "EXTRACTING"
    REDACTING = "REDACTING"
    PROCESSED = "PROCESSED"
    INDEXING = "INDEXING"
    INDEXED = "INDEXED"
    QUARANTINED = "QUARANTINED"
