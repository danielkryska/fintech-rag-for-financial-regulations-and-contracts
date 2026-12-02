"""Upload service: validate, create the ``UPLOADING`` record, presign the PUT.

PDF-only and the 50 MB ceiling are validated before a record exists; the
presigned URL is bound to ``application/pdf`` and the declared SHA-256 metadata.
Registration verifies the object again after the browser uploads it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import DocumentCreateRequest, DocumentCreateResponse, DocumentStatus
from rag.file_service.business.indexing import index_best_effort
from rag.file_service.business.presign import build_object_key
from rag.file_service.mappers import to_create_response
from rag.file_service.models import CONTENT_TYPE_PDF, RECORDS_ADMIN_ROLE, DocumentRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.raw_documents import RawDocumentsRepository
from rag.file_service.validation import require_acl_subset, require_size, sanitise_filename

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UploadService:
    """Creates an upload intent; returns ids and a short-lived presigned URL."""

    def __init__(  # noqa: PLR0913 - the service's explicit dependencies
        self,
        documents: DocumentsRepository,
        raw_documents: RawDocumentsRepository,
        *,
        file_index: FileIndexRepository,
        upload_ttl_seconds: int,
        max_upload_bytes: int,
        clock: Clock = _utcnow,
        id_factory: Callable[[], object] = uuid4,
    ) -> None:
        self._documents = documents
        self._raw = raw_documents
        self._file_index = file_index
        self._upload_ttl_seconds = upload_ttl_seconds
        self._max_upload_bytes = max_upload_bytes
        self._clock = clock
        self._id_factory = id_factory

    async def create(
        self,
        request: DocumentCreateRequest,
        entitlements: Entitlements,
        unit_of_work: UnitOfWork,
    ) -> DocumentCreateResponse:
        """Create the metadata record and return the upload instruction."""
        if not entitlements.has_role(RECORDS_ADMIN_ROLE):
            raise PermanentError(ErrorCode.FORBIDDEN, "records-admin role is required")
        filename = sanitise_filename(request.filename)
        require_size(request.sizeBytes, self._max_upload_bytes)
        require_acl_subset(request.aclGroups, entitlements.groups)

        doc_id = str(self._id_factory())
        version = 1
        now = self._clock()
        object_key = build_object_key(
            tenant=entitlements.tenant,
            doc_id=doc_id,
            version=version,
            filename=filename,
        )
        record = DocumentRecord(
            doc_id=doc_id,
            version=version,
            filename=filename,
            size_bytes=request.sizeBytes,
            sha256=request.sha256,
            mime=CONTENT_TYPE_PDF,
            acl_groups=tuple(request.aclGroups),
            doc_class=request.docClass,
            tenant=entitlements.tenant,
            status=DocumentStatus.UPLOADING,
            updated_at=now,
            uploader_id=entitlements.user_id,
            object_key=object_key,
        )
        await self._documents.put(record)
        upload_url = await self._raw.presign_put(
            object_key=object_key,
            sha256=request.sha256,
            content_length=request.sizeBytes,
            ttl_seconds=self._upload_ttl_seconds,
        )
        await index_best_effort(self._file_index, record)
        unit_of_work.add_audit(
            AuditEntry(
                tenant=record.tenant,
                stage="upload",
                outcome="ok",
                doc_id=record.doc_id,
                actor_id=entitlements.user_id,
                counts={"requested": 1},
            )
        )
        return to_create_response(
            doc_id=doc_id,
            version=version,
            upload_url=upload_url,
        )
