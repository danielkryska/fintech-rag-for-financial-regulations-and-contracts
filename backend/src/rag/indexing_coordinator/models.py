from __future__ import annotations

from dataclasses import dataclass

from rag.contracts.dtos import DocumentStatus


@dataclass(frozen=True, slots=True)
class DocumentInfo:
    doc_id: str
    version: int
    tenant: str
    status: DocumentStatus
    archived: bool
