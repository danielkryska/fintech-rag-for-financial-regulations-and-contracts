"""Document service: list, get, and update metadata for entitled callers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import (
    DocumentGet,
    DocumentList,
    DocumentSearchQuery,
    DocumentUpdateRequest,
)
from rag.file_service.business.indexing import index_best_effort
from rag.file_service.business.search import filter_visible
from rag.file_service.mappers import to_document_get, to_document_list
from rag.file_service.models import RECORDS_ADMIN_ROLE, DocumentRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.validation import require_acl_subset, sanitise_filename

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class DocumentService:
    """Reads and mutates document metadata; never returns an unentitled record."""

    def __init__(
        self,
        documents: DocumentsRepository,
        file_index: FileIndexRepository,
        *,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._file_index = file_index
        self._clock = clock

    async def list_visible(
        self,
        query: DocumentSearchQuery,
        entitlements: Entitlements,
    ) -> DocumentList:
        """Return the caller's visible files, optionally filtered by name/status."""
        if query.q:
            doc_ids = await self._file_index.search(
                filename_query=query.q,
                tenant=entitlements.tenant,
                acl_groups=entitlements.groups,
                status=query.status,
            )
            records = await self._documents.get_many(doc_ids)
        else:
            records = await self._documents.query_tenant(entitlements.tenant)
        visible = filter_visible(
            records,
            entitlements=entitlements,
            status=query.status,
        )
        visible.sort(key=lambda record: record.updated_at, reverse=True)
        return to_document_list(visible)

    async def get(self, doc_id: str, entitlements: Entitlements) -> DocumentGet:
        """Return one entitled document, or ``NOT_FOUND`` without leaking existence."""
        record = await self._load_entitled(doc_id, entitlements)
        return to_document_get(record)

    async def update(
        self,
        doc_id: str,
        request: DocumentUpdateRequest,
        entitlements: Entitlements,
        unit_of_work: UnitOfWork,
    ) -> DocumentGet:
        """Rename and/or update classification and ACL metadata (records-admin only)."""
        if not entitlements.has_role(RECORDS_ADMIN_ROLE):
            raise PermanentError(ErrorCode.FORBIDDEN, "records-admin role is required")
        record = await self._load_entitled(doc_id, entitlements)
        fields = request.model_fields_set
        filename = record.filename
        doc_class = record.doc_class
        acl_groups = record.acl_groups
        changed = False
        if request.filename is not None:
            filename = sanitise_filename(request.filename)
            changed = True
        if request.docClass is not None:
            doc_class = request.docClass
            changed = True
        if request.aclGroups is not None:
            require_acl_subset(request.aclGroups, entitlements.groups)
            acl_groups = tuple(request.aclGroups)
            changed = True
        if not changed or not fields:
            return to_document_get(record)

        updated = replace(
            record,
            filename=filename,
            doc_class=doc_class,
            acl_groups=acl_groups,
            updated_at=self._clock(),
        )
        written = await self._documents.update_metadata(
            updated,
            expected_version=record.version,
        )
        if not written:
            raise PermanentError(ErrorCode.CONFLICT, "the document changed concurrently")
        await index_best_effort(self._file_index, updated)
        unit_of_work.add_audit(
            AuditEntry(
                tenant=record.tenant,
                stage="document",
                outcome="ok",
                doc_id=record.doc_id,
                actor_id=entitlements.user_id,
                counts={"updated": 1},
            )
        )
        return to_document_get(updated)

    async def _load_entitled(
        self,
        doc_id: str,
        entitlements: Entitlements,
    ) -> DocumentRecord:
        record = await self._documents.get_latest(doc_id)
        if (
            record is None
            or record.tenant != entitlements.tenant
            or not entitlements.can_access(record.acl_groups)
        ):
            raise PermanentError(ErrorCode.NOT_FOUND, "the document was not found")
        return record
