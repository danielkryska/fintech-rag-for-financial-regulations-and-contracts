from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

QueryMode = Literal["normal", "retrievalOnly"]


@dataclass(frozen=True, slots=True)
class QuestionRecord:
    msg_id: str
    user_id: str
    tenant: str
    created_at: datetime
    status: str = "accepted"


@dataclass(frozen=True, slots=True)
class FeedbackRecord:
    msg_id: str
    user_id: str
    tenant: str
    rating: Literal["up", "down"]
    reason_code: str | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ChunkRecord:
    chunk_id: str
    doc_id: str
    tenant: str
    text: str
    section_path: tuple[str, ...]
    page_start: int
    page_end: int
    acl_groups: tuple[str, ...]
    doc_class: str
