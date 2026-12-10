"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ChunkPassage(BaseModel):
    """Redacted passage returned by GET /chunks/{chunkId} for the citation side panel. The text
    carries placeholders only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunkId: str = Field(pattern="^[a-f0-9]{16}$")
    docId: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=512)
    pageStart: int = Field(ge=1)
    pageEnd: int = Field(ge=1)
    text: str = Field(min_length=1)
