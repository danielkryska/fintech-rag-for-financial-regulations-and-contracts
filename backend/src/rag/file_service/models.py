"""Internal business types shared by the file-service services.

These are not wire contracts. ``DocumentRecord`` is the DynamoDB source-of-truth
record; the wire shapes stay in :mod:`rag.contracts`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rag.contracts.dtos import DocumentStatus

RECORDS_ADMIN_ROLE = "records-admin"
CONTENT_TYPE_PDF = "application/pdf"


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    """One document metadata record; DynamoDB is the source of truth."""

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
    current_step: str | None = None
    archived_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RawObjectInfo:
    """The subset of ``HeadObject`` the registration check reads."""

    size_bytes: int
    content_type: str
    sha256: str | None
    etag: str | None


@dataclass(frozen=True, slots=True)
class RegistrationTarget:
    """The record coordinates decoded from a raw-object key."""

    tenant: str
    doc_id: str
    version: int
    filename: str
