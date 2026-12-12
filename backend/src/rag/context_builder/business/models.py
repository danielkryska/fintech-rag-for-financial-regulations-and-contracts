from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChunkItem:
    chunk_id: str
    parent_id: str | None
    tenant: str
    text: str
    section_path: tuple[str, ...]
    page_start: int
    page_end: int
    acl_groups: tuple[str, ...]
    doc_class: str


@dataclass(frozen=True, slots=True)
class PassageCandidate:
    chunk_id: str
    parent_id: str
    title: str
    page_start: int
    page_end: int
    text: str
    rank: int
    doc_class: str = ""
