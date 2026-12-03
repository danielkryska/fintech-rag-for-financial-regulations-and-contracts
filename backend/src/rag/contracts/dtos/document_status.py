"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from enum import StrEnum


class DocumentStatus(StrEnum):
    """Lifecycle status of a document record. v1 reaches UPLOADING and REGISTERED in the files
    slice; later processing chunks add the remaining transitions.
    """

    UPLOADING = "UPLOADING"
    REGISTERED = "REGISTERED"
    EXTRACTING = "EXTRACTING"
    REDACTING = "REDACTING"
    PROCESSED = "PROCESSED"
    INDEXING = "INDEXING"
    INDEXED = "INDEXED"
    QUARANTINED = "QUARANTINED"
