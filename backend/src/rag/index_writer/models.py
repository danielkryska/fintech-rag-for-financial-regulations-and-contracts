from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ChunkEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    id: str = Field(min_length=1, max_length=64)
    is_parent: bool = Field(alias="isParent")
    section_path: tuple[str, ...] | None = Field(default=None, alias="sectionPath")
    core: tuple[int, int] | None = None
    text: str
    parent_id: str | None = Field(default=None, alias="parentId")
    prev_id: str | None = Field(default=None, alias="prevId")
    next_id: str | None = Field(default=None, alias="nextId")
    page_start: int = Field(default=0, alias="pageStart")
    page_end: int = Field(default=0, alias="pageEnd")
    entity_ids: tuple[str, ...] = Field(alias="entityIds")
    part: int = Field(default=0, ge=0)
    part_count: int = Field(default=0, alias="partCount", ge=0)


class ChunkDocument(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)

    doc_id: str = Field(alias="docId", min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str
    chunk_count: int = Field(alias="chunkCount", ge=0)
    chunks: list[ChunkEntry]


@dataclass(frozen=True, slots=True)
class DocumentMetadata:
    doc_id: str
    version: int
    tenant: str
    acl_groups: tuple[str, ...]
    doc_class: str
    archived: bool


@dataclass(frozen=True, slots=True)
class ChunkStoreItem:
    chunk_id: str
    doc_id: str
    version: int
    tenant: str
    is_parent: bool
    text: str
    section_path: tuple[str, ...]
    parent_id: str | None
    prev_id: str | None
    next_id: str | None
    page_start: int
    page_end: int
    core: tuple[int, int] | None
    part: int
    part_count: int
    entity_ids: tuple[str, ...]
    content_hash: str | None
    acl_groups: tuple[str, ...]
    doc_class: str


@dataclass(frozen=True, slots=True)
class IndexAction:
    chunk_id: str
    document: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CleanupRequest:
    doc_id: str
    version: int


@dataclass(frozen=True, slots=True)
class IndexedRequest:
    doc_id: str
    version: int
    at: datetime
