from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from rag.commons.auth import Entitlements
from rag.commons.errors import AppError, ErrorCode, PermanentError
from rag.commons.iso_time import to_iso
from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import (
    DocumentGet,
    DocumentList,
    DocumentSearchQuery,
    DocumentStatus,
    DocumentUpdateRequest,
    FileProcessedEvent,
    Manifest,
)
from rag.file_service.business.indexing import index_best_effort, processed_manifest_key
from rag.file_service.business.search import filter_visible
from rag.file_service.mappers import to_document_get, to_document_list
from rag.file_service.models import RECORDS_ADMIN_ROLE, DocumentRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.events import ProcessedEventRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.processed import ProcessedManifestRepository
from rag.file_service.validation import require_acl_subset, sanitise_filename

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class _RequestedChange:
    filename: str
    doc_class: str
    acl_groups: tuple[str, ...]
    changed: bool
    acl_changed: bool
    class_changed: bool


class DocumentService:
    def __init__(
        self,
        documents: DocumentsRepository,
        file_index: FileIndexRepository,
        *,
        processed: ProcessedManifestRepository | None = None,
        events: ProcessedEventRepository | None = None,
        clock: Clock = _utcnow,
    ) -> None:
        self._documents = documents
        self._file_index = file_index
        self._processed = processed
        self._events = events
        self._clock = clock

    async def list_visible(
        self,
        query: DocumentSearchQuery,
        entitlements: Entitlements,
    ) -> DocumentList:
        if query.q:
            doc_ids = await self._file_index.search(
                filename_query=query.q,
                tenant=entitlements.tenant,
                acl_groups=entitlements.groups,
                status=None,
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
        if not entitlements.has_role(RECORDS_ADMIN_ROLE):
            raise PermanentError(ErrorCode.FORBIDDEN, "records-admin role is required")
        record = await self._load_entitled(doc_id, entitlements)
        change = _requested_change(record, request, entitlements)
        if not change.changed or not request.model_fields_set:
            return to_document_get(record)

        if record.status is DocumentStatus.INDEXING:
            if record.reindex_pending:
                if _request_differs(record, change):
                    raise PermanentError(
                        ErrorCode.CONFLICT,
                        "the version is being reindexed; retry the change after INDEXED",
                    )
                await self._republish_pending(record)
                await index_best_effort(self._file_index, record)
                return to_document_get(record)
            if change.acl_changed or change.class_changed:
                raise PermanentError(
                    ErrorCode.CONFLICT,
                    "the version is being indexed; retry the change after INDEXED",
                )

        manifest = await self._manifest_for_reindex(
            record,
            change.acl_changed,
            change.class_changed,
        )
        now = self._clock()
        updated = replace(
            record,
            filename=change.filename,
            doc_class=change.doc_class,
            acl_groups=change.acl_groups,
            updated_at=now,
        )

        if manifest is not None:
            result = await self._reindex(record, updated, manifest, at=now)
            reindexed = True
        else:
            result = await self._update_metadata(record, updated)
            reindexed = False

        await index_best_effort(self._file_index, result)
        counts = {"updated": 1}
        if reindexed:
            counts["reindexed"] = 1
        unit_of_work.add_audit(
            AuditEntry(
                tenant=record.tenant,
                stage="document",
                outcome="ok",
                doc_id=record.doc_id,
                actor_id=entitlements.user_id,
                counts=counts,
            )
        )
        return to_document_get(result)

    async def _reindex(
        self,
        record: DocumentRecord,
        updated: DocumentRecord,
        manifest: Manifest,
        *,
        at: datetime,
    ) -> DocumentRecord:
        events = self._require_events()
        pending = replace(updated, status=DocumentStatus.INDEXING, reindex_pending=True)
        written = await self._documents.update_and_mark_indexing(
            pending,
            previous_acl_groups=record.acl_groups,
            previous_doc_class=record.doc_class,
            previous_updated_at=record.updated_at,
            expected_version=record.version,
        )
        if not written:
            raise PermanentError(ErrorCode.CONFLICT, "the document changed concurrently")
        try:
            await events.publish(_file_processed_event(record, manifest, at=at))
        except AppError:
            await self._compensate(pending, record, filename=updated.filename)
            raise
        return pending

    async def _update_metadata(
        self,
        record: DocumentRecord,
        updated: DocumentRecord,
    ) -> DocumentRecord:
        written = await self._documents.update_metadata(
            updated,
            expected_version=record.version,
        )
        if not written:
            raise PermanentError(ErrorCode.CONFLICT, "the document changed concurrently")
        return updated

    async def _republish_pending(self, record: DocumentRecord) -> None:
        events = self._require_events()
        manifest = await self._load_manifest(record)
        await events.publish(_file_processed_event(record, manifest, at=self._clock()))

    async def _compensate(
        self,
        pending: DocumentRecord,
        previous: DocumentRecord,
        *,
        filename: str,
    ) -> None:
        restored = await self._documents.restore_indexed(
            pending,
            previous_acl_groups=previous.acl_groups,
            previous_doc_class=previous.doc_class,
        )
        if restored:
            await index_best_effort(
                self._file_index,
                replace(previous, filename=filename, updated_at=pending.updated_at),
            )
        else:
            await index_best_effort(self._file_index, pending)

    async def _manifest_for_reindex(
        self,
        record: DocumentRecord,
        acl_changed: bool,
        class_changed: bool,
    ) -> Manifest | None:
        if (
            record.status is not DocumentStatus.INDEXED
            or record.archived
            or not (acl_changed or class_changed)
        ):
            return None
        return await self._load_manifest(record)

    async def _load_manifest(self, record: DocumentRecord) -> Manifest:
        if self._processed is None:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the processed store is not configured",
            )
        manifest = await self._processed.get(
            processed_manifest_key(record.tenant, record.doc_id, record.version)
        )
        if (manifest.docId, manifest.version, manifest.tenant) != (
            record.doc_id,
            record.version,
            record.tenant,
        ):
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the manifest does not match the document",
            )
        return manifest

    def _require_events(self) -> ProcessedEventRepository:
        if self._events is None:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the event bus is not configured",
            )
        return self._events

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


def _requested_change(
    record: DocumentRecord,
    request: DocumentUpdateRequest,
    entitlements: Entitlements,
) -> _RequestedChange:
    filename = record.filename
    doc_class = record.doc_class
    acl_groups = record.acl_groups
    changed = False
    acl_changed = False
    class_changed = False
    if request.filename is not None:
        filename = sanitise_filename(request.filename)
        changed = True
    if request.docClass is not None:
        doc_class = request.docClass
        class_changed = request.docClass != record.doc_class
        changed = True
    if request.aclGroups is not None:
        require_acl_subset(request.aclGroups, entitlements.groups)
        acl_groups = tuple(request.aclGroups)
        acl_changed = acl_groups != record.acl_groups
        changed = True
    return _RequestedChange(
        filename=filename,
        doc_class=doc_class,
        acl_groups=acl_groups,
        changed=changed,
        acl_changed=acl_changed,
        class_changed=class_changed,
    )


def _request_differs(record: DocumentRecord, change: _RequestedChange) -> bool:
    return (
        change.filename != record.filename
        or change.doc_class != record.doc_class
        or change.acl_groups != record.acl_groups
    )


def _file_processed_event(
    record: DocumentRecord,
    manifest: Manifest,
    *,
    at: datetime,
) -> FileProcessedEvent:
    return FileProcessedEvent(
        docId=record.doc_id,
        version=record.version,
        tenant=record.tenant,
        manifestKey=processed_manifest_key(record.tenant, record.doc_id, record.version),
        chunkCount=manifest.chunkCount,
        processedAt=to_iso(at),
    )
