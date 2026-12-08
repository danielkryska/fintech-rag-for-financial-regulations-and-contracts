"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class IndexWriteJob(BaseModel):
    """One batch of child chunk ids for the index writer. The writer reads text and chunk
    metadata from chunksKey, tenant/ACL/class filters from manifestKey, and vectors from the
    embedding cache by content hash. The job carries ids only; vectors never travel in a
    message.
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
    manifestKey: str = Field(min_length=1, max_length=1024)
    chunkIds: list[str] = Field(min_length=1, max_length=64)
    batchIndex: int = Field(ge=1)
    batchCount: int = Field(ge=1)
