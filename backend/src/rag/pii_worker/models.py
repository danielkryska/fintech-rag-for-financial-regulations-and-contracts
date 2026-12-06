from __future__ import annotations

from pydantic import ConfigDict, Field

from rag.commons.messaging import CamelModel, to_camel


class ChunkEntry(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")

    id: str = Field(min_length=1, max_length=64)
    text: str


class ChunkDocument(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")

    doc_id: str = Field(alias="docId", min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str = Field(min_length=1)
    chunks: list[ChunkEntry]
