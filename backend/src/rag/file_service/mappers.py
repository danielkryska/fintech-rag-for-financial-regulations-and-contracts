from __future__ import annotations

from rag.contracts.dtos import (
    DocumentCreateResponse,
    DocumentGet,
    DocumentList,
    DocumentStatus,
)
from rag.file_service.models import DocumentRecord
from rag.file_service.repositories.documents import to_iso


def to_document_get(record: DocumentRecord) -> DocumentGet:
    return DocumentGet(
        docId=record.doc_id,
        version=record.version,
        filename=record.filename,
        sizeBytes=record.size_bytes,
        sha256=record.sha256,
        mime=record.mime,
        aclGroups=list(record.acl_groups),
        docClass=record.doc_class,
        tenant=record.tenant,
        status=DocumentStatus(record.status),
        archived=record.archived,
        reasonCode=record.reason_code,
        currentStep=record.current_step,
        attempts=record.attempts,
        startedAt=to_iso(record.started_at) if record.started_at else None,
        updatedAt=to_iso(record.updated_at),
        uploaderId=record.uploader_id,
    )


def to_document_list(records: list[DocumentRecord]) -> DocumentList:
    items = [to_document_get(record) for record in records]
    return DocumentList(items=items, total=len(items))


def to_create_response(
    *,
    doc_id: str,
    version: int,
    upload_url: str,
) -> DocumentCreateResponse:
    return DocumentCreateResponse(docId=doc_id, version=version, uploadUrl=upload_url)
