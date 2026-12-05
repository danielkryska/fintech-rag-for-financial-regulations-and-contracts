"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class DocumentStatus(StrEnum):
    """Lifecycle status of a document record across the files and processing slices."""

    UPLOADING = "UPLOADING"
    REGISTERED = "REGISTERED"
    EXTRACTING = "EXTRACTING"
    REDACTING = "REDACTING"
    PROCESSED = "PROCESSED"
    INDEXING = "INDEXING"
    INDEXED = "INDEXED"
    QUARANTINED = "QUARANTINED"
