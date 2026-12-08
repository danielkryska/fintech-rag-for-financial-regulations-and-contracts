from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingStep

RECORDS_ADMIN_ROLE = "records-admin"
CONTENT_TYPE_PDF = "application/pdf"


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    doc_id: str
    version: int
    filename: str
    size_bytes: int
    sha256: str
    mime: str
    acl_groups: tuple[str, ...]
    doc_class: str
    tenant: str
    status: DocumentStatus
    updated_at: datetime
    uploader_id: str
    object_key: str
    archived: bool = False
    reason_code: str | None = None
    current_step: ProcessingStep | None = None
    attempts: int = 0
    started_at: datetime | None = None
    archived_at: datetime | None = None
    reindex_pending: bool = False


@dataclass(frozen=True, slots=True)
class RawObjectInfo:
    size_bytes: int
    content_type: str
    sha256: str | None
    etag: str | None


@dataclass(frozen=True, slots=True)
class RegistrationTarget:
    tenant: str
    doc_id: str
    version: int
    filename: str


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
