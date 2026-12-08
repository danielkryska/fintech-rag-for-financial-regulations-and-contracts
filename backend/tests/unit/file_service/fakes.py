from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.uow import UnitOfWork
from rag.contracts.dtos import (
    DocumentStatus,
    FileProcessedEvent,
    FileStatus,
    Manifest,
    ProcessingStep,
)
from rag.file_service.models import DocumentRecord, ProcessingRecord, RawObjectInfo
from rag.file_service.repositories.directory import DirectoryRepository, DirectoryUser
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.processed import ProcessedManifestRepository
from rag.file_service.repositories.processing import ProcessingRepository
from rag.file_service.repositories.raw_documents import RawDocumentsRepository

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
SHA = "a" * 64


def make_record(**overrides: Any) -> DocumentRecord:
    values: dict[str, Any] = {
        "doc_id": "doc-1",
        "version": 1,
        "filename": "policy.pdf",
        "size_bytes": 100,
        "sha256": SHA,
        "mime": "application/pdf",
        "acl_groups": ("/acme/geneva",),
        "doc_class": "regulated",
        "tenant": "acme",
        "status": DocumentStatus.UPLOADING,
        "updated_at": NOW,
        "uploader_id": "rita",
        "object_key": "raw/acme/doc-1/1/policy.pdf",
    }
    values.update(overrides)
    return DocumentRecord(**values)


def make_processing_record(**overrides: Any) -> ProcessingRecord:
    values: dict[str, Any] = {
        "doc_id": "doc-1",
        "version": 1,
        "tenant": "acme",
        "status": FileStatus.QUARANTINED,
        "current_step": None,
        "completed_steps": (ProcessingStep.REGISTER,),
        "attempts": 1,
        "started_at": NOW,
        "updated_at": NOW,
        "completed_at": NOW,
        "reason_code": "PDF_ENCRYPTED",
    }
    values.update(overrides)
    return ProcessingRecord(**values)


def make_entitlements(**overrides: Any) -> Entitlements:
    values: dict[str, Any] = {
        "user_id": "rita",
        "tenant": "acme",
        "roles": frozenset({"user", "records-admin"}),
        "groups": frozenset({"/acme/geneva"}),
    }
    values.update(overrides)
    return Entitlements(**values)


def object_info(**overrides: Any) -> RawObjectInfo:
    values: dict[str, Any] = {
        "size_bytes": 100,
        "content_type": "application/pdf",
        "sha256": SHA,
        "etag": "etag-1",
    }
    values.update(overrides)
    return RawObjectInfo(**values)


class FakeDocuments(DocumentsRepository):
    def __init__(self, records: list[DocumentRecord] | None = None) -> None:
        self.records = {record.doc_id: record for record in (records or [])}
        self.put_calls: list[DocumentRecord] = []
        self.update_calls: list[DocumentRecord] = []
        self.registered: list[str] = []
        self.quarantined: list[tuple[str, str]] = []
        self.archived: list[str] = []
        self.indexing: list[str] = []
        self.restored: list[str] = []
        self.resets: list[tuple[str, DocumentStatus, ProcessingStep]] = []
        self.conditional_fails = False
        self.mark_indexing_fails = False
        self.restore_fails = False
        self.raise_on_get: Exception | None = None

    async def put(self, record: DocumentRecord) -> None:
        self.put_calls.append(record)
        self.records[record.doc_id] = record

    async def get_latest(self, doc_id: str) -> DocumentRecord | None:
        if self.raise_on_get is not None:
            raise self.raise_on_get
        return self.records.get(doc_id)

    async def get_many(self, doc_ids: Any) -> list[DocumentRecord]:
        return [self.records[doc_id] for doc_id in doc_ids if doc_id in self.records]

    async def query_tenant(self, tenant: str) -> list[DocumentRecord]:
        return [record for record in self.records.values() if record.tenant == tenant]

    async def update_metadata(
        self,
        record: DocumentRecord,
        *,
        expected_version: int,
    ) -> bool:
        self.update_calls.append(record)
        if self.conditional_fails:
            return False
        self.records[record.doc_id] = record
        return True

    async def update_and_mark_indexing(
        self,
        record: DocumentRecord,
        *,
        previous_acl_groups: tuple[str, ...],
        previous_doc_class: str,
        previous_updated_at: datetime,
        expected_version: int,
    ) -> bool:
        self.indexing.append(record.doc_id)
        current = self.records.get(record.doc_id, record)
        if (
            self.conditional_fails
            or self.mark_indexing_fails
            or current.archived
            or current.status is not DocumentStatus.INDEXED
            or current.version != expected_version
            or current.acl_groups != previous_acl_groups
            or current.doc_class != previous_doc_class
            or current.updated_at != previous_updated_at
        ):
            return False
        self.records[record.doc_id] = record
        return True

    async def restore_indexed(
        self,
        record: DocumentRecord,
        *,
        previous_acl_groups: tuple[str, ...],
        previous_doc_class: str,
    ) -> bool:
        self.restored.append(record.doc_id)
        current = self.records.get(record.doc_id, record)
        if (
            self.conditional_fails
            or self.restore_fails
            or current.status is not DocumentStatus.INDEXING
            or not current.reindex_pending
        ):
            return False
        self.records[record.doc_id] = replace(
            current,
            status=DocumentStatus.INDEXED,
            reindex_pending=False,
            acl_groups=previous_acl_groups,
            doc_class=previous_doc_class,
        )
        return True

    async def mark_registered(
        self,
        record: DocumentRecord,
        *,
        registered_at: datetime,
    ) -> bool:
        self.registered.append(record.doc_id)
        if self.conditional_fails:
            return False
        self.records[record.doc_id] = replace(
            record,
            status=DocumentStatus.REGISTERED,
            updated_at=registered_at,
        )
        return True

    async def mark_quarantined(
        self,
        record: DocumentRecord,
        *,
        reason_code: str,
        quarantined_at: datetime,
    ) -> bool:
        self.quarantined.append((record.doc_id, reason_code))
        if self.conditional_fails:
            return False
        self.records[record.doc_id] = replace(
            record,
            status=DocumentStatus.QUARANTINED,
            reason_code=reason_code,
            updated_at=quarantined_at,
        )
        return True

    async def mark_archived(
        self,
        record: DocumentRecord,
        *,
        archived_at: datetime,
    ) -> bool:
        self.archived.append(record.doc_id)
        if self.conditional_fails:
            return False
        self.records[record.doc_id] = replace(
            record,
            archived=True,
            archived_at=archived_at,
            updated_at=archived_at,
        )
        return True

    async def reset_processing(  # noqa: PLR0913 - mirrors the repository signature
        self,
        record: DocumentRecord,
        *,
        status: DocumentStatus,
        current_step: ProcessingStep,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> bool:
        self.resets.append((record.doc_id, status, current_step))
        current = self.records.get(record.doc_id, record)
        if (
            self.conditional_fails
            or current.archived
            or current.status is not DocumentStatus.QUARANTINED
        ):
            return False
        self.records[record.doc_id] = replace(
            current,
            status=status,
            current_step=current_step,
            attempts=attempts,
            started_at=started_at,
            reason_code=None,
            updated_at=at,
        )
        return True


class FakeProcessing(ProcessingRepository):
    def __init__(self, records: list[ProcessingRecord] | None = None) -> None:
        self.records = {f"{record.doc_id}#{record.version}": record for record in (records or [])}
        self.reset_calls: list[tuple[str, ProcessingStep, FileStatus, int]] = []
        self.conditional_fails = False

    async def get(self, doc_id: str, version: int) -> ProcessingRecord | None:
        return self.records.get(f"{doc_id}#{version}")

    async def reset_for_retry(  # noqa: PLR0913 - mirrors the repository signature
        self,
        record: ProcessingRecord,
        *,
        step: ProcessingStep,
        status: FileStatus,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> bool:
        self.reset_calls.append((record.doc_id, step, status, attempts))
        key = f"{record.doc_id}#{record.version}"
        current = self.records.get(key, record)
        if self.conditional_fails or current.status is not FileStatus.QUARANTINED:
            return False
        self.records[key] = replace(
            current,
            status=status,
            current_step=step,
            attempts=attempts,
            started_at=started_at,
            updated_at=at,
            completed_at=None,
            reason_code=None,
        )
        return True


class FakeRaw(RawDocumentsRepository):
    def __init__(
        self,
        objects: dict[str, RawObjectInfo] | None = None,
        *,
        max_bytes: int = 52_428_800,
        contents: dict[str, bytes] | None = None,
    ) -> None:
        self.objects = dict(objects or {})
        self.contents = dict(contents or {})
        self._max_bytes = max_bytes
        self.presign_calls: list[dict[str, Any]] = []

    async def presign_put(
        self,
        *,
        object_key: str,
        sha256: str,
        content_length: int,
        ttl_seconds: int,
    ) -> str:
        self.presign_calls.append(
            {
                "object_key": object_key,
                "sha256": sha256,
                "content_length": content_length,
                "ttl_seconds": ttl_seconds,
            }
        )
        return f"https://s3.test/{object_key}?X-Amz-Signature=test"

    async def head(self, object_key: str) -> RawObjectInfo | None:
        return self.objects.get(object_key)

    async def stream(self, object_key: str) -> AsyncGenerator[bytes, None]:
        content = self.contents.get(object_key)
        if content is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "the raw object does not exist")
        for offset in range(0, len(content), 4):
            yield content[offset : offset + 4]

    @property
    def max_upload_bytes(self) -> int:
        return self._max_bytes


class FakeFileIndex(FileIndexRepository):
    def __init__(
        self,
        doc_ids: tuple[str, ...] = (),
        *,
        search_error: Exception | None = None,
        index_error: Exception | None = None,
    ) -> None:
        self.doc_ids = doc_ids
        self.search_error = search_error
        self.index_error = index_error
        self.calls: list[dict[str, Any]] = []
        self.indexed: list[DocumentRecord] = []

    async def search(
        self,
        *,
        filename_query: str,
        tenant: str,
        acl_groups: frozenset[str],
        status: DocumentStatus | None,
    ) -> tuple[str, ...]:
        self.calls.append(
            {
                "filename_query": filename_query,
                "tenant": tenant,
                "acl_groups": acl_groups,
                "status": status,
            }
        )
        if self.search_error is not None:
            raise self.search_error
        return self.doc_ids

    async def index_document(self, record: DocumentRecord) -> None:
        if self.index_error is not None:
            raise self.index_error
        self.indexed.append(record)


def make_manifest(**overrides: Any) -> Manifest:
    values: dict[str, Any] = {
        "docId": "doc-1",
        "version": 1,
        "tenant": "acme",
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
        "chunkCount": 2,
        "contentHashes": {"chunk-1": SHA, "chunk-2": SHA},
    }
    values.update(overrides)
    return Manifest(**values)


class FakeProcessedManifest(ProcessedManifestRepository):
    def __init__(
        self,
        manifests: dict[str, Manifest] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.manifests = dict(manifests or {})
        self.error = error
        self.reads: list[str] = []

    async def get(self, manifest_key: str) -> Manifest:
        self.reads.append(manifest_key)
        if self.error is not None:
            raise self.error
        manifest = self.manifests.get(manifest_key)
        if manifest is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "missing")
        return manifest


class FakeDirectory(DirectoryRepository):
    def __init__(
        self,
        users: dict[str, DirectoryUser] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.users = dict(users or {})
        self.error = error
        self.calls = 0

    async def fetch(self, user_id: str) -> DirectoryUser | None:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.users.get(user_id)


class RecordingUnitOfWork(UnitOfWork):
    def __init__(self) -> None:
        super().__init__()
        self.commits = 0
        self.rollbacks = 0
        self.committed_entries: tuple[Any, ...] = ()

    async def _commit(self) -> None:
        self.commits += 1
        self.committed_entries = self.audit_entries

    async def rollback(self) -> None:
        self.rollbacks += 1
        await super().rollback()


class FakeQueue:
    def __init__(self) -> None:
        self.messages: list[Any] = []

    async def send(self, message: Any) -> None:
        self.messages.append(message)


class FakeEvents:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.published: list[FileProcessedEvent] = []

    async def publish(self, event: FileProcessedEvent) -> None:
        if self.error is not None:
            raise self.error
        self.published.append(event)


class FakeMonotonic:
    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FixedDateTime:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> None:
        self.now += timedelta(**kwargs)


def registration_body(key: str, *, size: int = 100) -> str:
    return json.dumps(
        {
            "version": "0",
            "id": "event-1",
            "detail-type": "Object Created",
            "source": "aws.s3",
            "detail": {
                "bucket": {"name": "rag-raw-docs"},
                "object": {"key": key, "size": size},
            },
        }
    )


def direct_s3_body(key: str, *, size: int = 100) -> str:
    return json.dumps(
        {
            "Records": [
                {
                    "eventName": "ObjectCreated:Put",
                    "s3": {
                        "bucket": {"name": "rag-raw-docs"},
                        "object": {"key": key, "size": size},
                    },
                }
            ]
        }
    )


@dataclass
class FakeRegistration:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def handle_message(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


@dataclass
class FakeApplication:
    dispatcher: Any
    registration: FakeRegistration = field(default_factory=FakeRegistration)
    cors_allow_origin: str | None = None
