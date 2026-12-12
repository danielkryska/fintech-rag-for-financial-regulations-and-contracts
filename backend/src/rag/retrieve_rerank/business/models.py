from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk_id: str
    parent_id: str
    doc_class: str
    entity_ids: tuple[str, ...]
    score: float
    text: str = ""


@dataclass(frozen=True, slots=True)
class FusedHit:
    chunk_id: str
    parent_id: str
    doc_class: str
    entity_ids: tuple[str, ...]
    score: float
    found_by: tuple[str, ...]
    text: str = ""
