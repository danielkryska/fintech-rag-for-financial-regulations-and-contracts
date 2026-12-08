from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos import DocumentStatus


@dataclass(frozen=True, slots=True)
class DocumentInfo:
    doc_id: str
    version: int
    tenant: str
    acl_groups: tuple[str, ...]
    doc_class: str
    status: DocumentStatus
    archived: bool


class ChunkEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    id: str = Field(min_length=1, max_length=64)
    is_parent: bool = Field(alias="isParent")
    section_path: tuple[str, ...] | None = Field(default=None, alias="sectionPath")
    core: tuple[int, int] | None = None
    text: str


class ChunkDocument(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    doc_id: str = Field(alias="docId", min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str
    chunk_count: int = Field(alias="chunkCount", ge=0)
    chunks: list[ChunkEntry]
