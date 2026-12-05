from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingStep


@dataclass(frozen=True, slots=True)
class DocumentInfo:
    doc_id: str
    version: int
    tenant: str
    filename: str
    object_key: str
    status: DocumentStatus
    archived: bool


@dataclass(frozen=True, slots=True)
class ProcessingRecord:
    doc_id: str
    version: int
    tenant: str
    status: FileStatus
    current_step: ProcessingStep | None
    completed_steps: tuple[ProcessingStep, ...]
    attempts: int
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    reason_code: str | None = None

    def has_completed(self, step: ProcessingStep) -> bool:
        return step in self.completed_steps
