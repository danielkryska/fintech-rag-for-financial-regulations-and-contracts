"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class FileStatus(StrEnum):
    """Lifecycle status of a document version in the processing pipeline."""

    UPLOADING = "UPLOADING"
    REGISTERED = "REGISTERED"
    EXTRACTING = "EXTRACTING"
    REDACTING = "REDACTING"
    PROCESSED = "PROCESSED"
    INDEXING = "INDEXING"
    INDEXED = "INDEXED"
    QUARANTINED = "QUARANTINED"
