"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class FileProcessedEvent(BaseModel):
    """Event emitted when a document version reaches PROCESSED and its manifest is written to the
    processed store. Consumers fetch the payload from the manifest pointer.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    manifestKey: str = Field(min_length=1, max_length=1024)
    chunkCount: int = Field(ge=0)
    processedAt: str
