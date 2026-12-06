"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class EmbedJob(BaseModel):
    """One batch of at most 64 child chunk ids for the embedding worker. The worker reads the
    redacted chunk texts from chunksKey, embeds cache misses through the profile's model,
    writes the cache items, and forwards the same ids as an IndexWriteJob. The job carries ids
    only; vectors never travel in a message.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    embeddingModel: str = Field(
        min_length=1,
        max_length=128,
        pattern="^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )
    chunksKey: str = Field(min_length=1, max_length=1024)
    chunkIds: list[str] = Field(min_length=1, max_length=64)
    batchIndex: int = Field(ge=1)
    batchCount: int = Field(ge=1)
