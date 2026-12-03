"""Archive service: set the archive flag and write the audit entry (ADR-0006).

Nothing is deleted. The record and the raw object stay in place; the metadata
record gains ``archived = true`` and an ``archivedAt`` timestamp, and the move is
audited with the caller's reason code.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import DocumentArchiveRequest, DocumentGet
from rag.file_service.business.indexing import index_best_effort
from rag.file_service.mappers import to_document_get
from rag.file_service.models import RECORDS_ADMIN_ROLE, DocumentRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ArchiveService:
    """Archives a document for a records administrator; idempotent and audited."""

    def __init__(
        self,
        documents: DocumentsRepository,
        *,
        file_index: FileIndexRepository,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._file_index = file_index
        self._clock = clock

    async def archive(
        self,
        doc_id: str,
        request: DocumentArchiveRequest,
        entitlements: Entitlements,
        unit_of_work: UnitOfWork,
    ) -> DocumentGet:
        """Set the archive flag; a repeat call is a harmless no-op."""
        if not entitlements.has_role(RECORDS_ADMIN_ROLE):
            raise PermanentError(ErrorCode.FORBIDDEN, "records-admin role is required")
        record = await self._load_entitled(doc_id, entitlements)
        if record.archived:
            return to_document_get(record)

        now = self._clock()
        written = await self._documents.mark_archived(record, archived_at=now)
        if not written:
            latest = await self._documents.get_latest(doc_id)
            if latest is not None and latest.archived:
                return to_document_get(latest)
            raise PermanentError(ErrorCode.CONFLICT, "the document changed concurrently")

        archived = replace(record, archived=True, archived_at=now, updated_at=now)
        await index_best_effort(self._file_index, archived)
        unit_of_work.add_audit(
            AuditEntry(
                tenant=record.tenant,
                stage="archive",
                outcome="ok",
                doc_id=record.doc_id,
                actor_id=entitlements.user_id,
                reason_code=request.reasonCode,
                counts={"archived": 1},
            )
        )
        return to_document_get(archived)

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
