from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import DocumentStatus, EmbedJob, FileProcessedEvent, Manifest
from rag.indexing_coordinator.business.coordinator import IndexingCoordinatorService
from rag.indexing_coordinator.models import DocumentInfo
from rag.indexing_coordinator.repositories.documents import IndexingDocumentsRepository
from rag.indexing_coordinator.repositories.embedding_queue import EmbeddingQueueRepository
from rag.indexing_coordinator.repositories.processed_store import ProcessedStoreRepository
from rag.indexing_coordinator.uow import IndexingCoordinatorUnitOfWork

NOW = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
DOC_ID = "doc-1"
TENANT = "acme"
VERSION = 1
MANIFEST_KEY = "processed/acme/doc-1/v1/manifest.json"
CHUNKS_KEY = "processed/acme/doc-1/v1/chunks.json"
EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"


def chunk_ids(count: int) -> list[str]:
    return [f"{index:016x}" for index in range(1, count + 1)]


def make_manifest(
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    chunk_count: int | None = None,
    ids: list[str] | None = None,
) -> Manifest:
    identifiers = chunk_ids(chunk_count if chunk_count is not None else 2) if ids is None else ids
    return Manifest(
        docId=doc_id,
        version=version,
        tenant=tenant,
        aclGroups=["/acme/geneva"],
        docClass="regulated",
        chunkCount=len(identifiers) if chunk_count is None else chunk_count,
        contentHashes={identifier: "a" * 64 for identifier in identifiers},
    )


def make_event(
    *,
    doc_id: str = DOC_ID,
    version: int = VERSION,
    tenant: str = TENANT,
    manifest_key: str = MANIFEST_KEY,
    chunk_count: int | None = None,
) -> FileProcessedEvent:
    return FileProcessedEvent(
        docId=doc_id,
        version=version,
        tenant=tenant,
        manifestKey=manifest_key,
        chunkCount=2 if chunk_count is None else chunk_count,
        processedAt="2026-12-06T10:00:00Z",
    )


def make_document(**overrides: Any) -> DocumentInfo:
    values: dict[str, Any] = {
        "doc_id": DOC_ID,
        "version": VERSION,
        "tenant": TENANT,
        "status": DocumentStatus.PROCESSED,
        "archived": False,
    }
    values.update(overrides)
    return DocumentInfo(**values)


def event_body(
    event: FileProcessedEvent,
    *,
    envelope: bool = True,
    source: str | None = "rag.ingestion",
    detail_type: str | None = "FileProcessed",
) -> str:
    detail = json.loads(event.model_dump_json(by_alias=True))
    if not envelope:
        return json.dumps(detail)
    payload: dict[str, Any] = {
        "version": "0",
        "id": "evt-1",
        "detail-type": detail_type,
        "source": source,
        "account": "000000000000",
        "time": "2026-12-06T10:00:00Z",
        "region": "eu-central-1",
        "resources": [],
        "detail": detail,
    }
    return json.dumps(payload)


def message(
    body: str,
    *,
    receive_count: int = 1,
    message_id: str = "msg-1",
) -> IncomingMessage:
    return IncomingMessage(
        message_id=message_id,
        receipt_handle="rh-1",
        body=body,
        receive_count=receive_count,
    )


def _key(doc_id: str, version: int) -> tuple[str, int]:
    return doc_id, version


class FakeProcessedStore(ProcessedStoreRepository):
    def __init__(
        self,
        manifests: dict[str, Manifest] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.manifests = dict(manifests or {})
        self.error = error
        self.reads: list[str] = []

    async def get_manifest(self, manifest_key: str) -> Manifest:
        self.reads.append(manifest_key)
        if self.error is not None:
            raise self.error
        manifest = self.manifests.get(manifest_key)
        if manifest is None:
            raise PermanentError(ErrorCode.NOT_FOUND, "missing")
        return manifest


class FakeDocuments(IndexingDocumentsRepository):
    def __init__(
        self,
        documents: list[DocumentInfo] | None = None,
        *,
        conditional_fails: bool = False,
        get_error: Exception | None = None,
    ) -> None:
        self.records = {
            _key(document.doc_id, document.version): document for document in documents or []
        }
        self.conditional_fails = conditional_fails
        self.get_error = get_error
        self.indexing_calls: list[tuple[str, int]] = []
        self.indexed_calls: list[tuple[str, int]] = []
        self.trace: list[str] = []

    async def get(self, doc_id: str, version: int) -> DocumentInfo | None:
        if self.get_error is not None:
            raise self.get_error
        return self.records.get(_key(doc_id, version))

    async def mark_indexing(self, document: DocumentInfo, *, at: datetime) -> bool:
        self.trace.append("mark_indexing")
        if self.conditional_fails:
            return False
        current = self.records.get(_key(document.doc_id, document.version))
        if current is None or current.archived or current.status is not DocumentStatus.PROCESSED:
            return False
        self.records[_key(document.doc_id, document.version)] = replace(
            current,
            status=DocumentStatus.INDEXING,
        )
        self.indexing_calls.append(_key(document.doc_id, document.version))
        return True

    async def mark_indexed(self, document: DocumentInfo, *, at: datetime) -> bool:
        self.trace.append("mark_indexed")
        if self.conditional_fails:
            return False
        current = self.records.get(_key(document.doc_id, document.version))
        if (
            current is None
            or current.archived
            or current.status not in (DocumentStatus.PROCESSED, DocumentStatus.INDEXING)
        ):
            return False
        self.records[_key(document.doc_id, document.version)] = replace(
            current,
            status=DocumentStatus.INDEXED,
        )
        self.indexed_calls.append(_key(document.doc_id, document.version))
        return True


class FakeQueue(EmbeddingQueueRepository):
    def __init__(self, *, send_error: Exception | None = None) -> None:
        self.messages: list[Any] = []
        self.send_error = send_error
        self.trace: list[str] = []

    async def send(self, message: Any) -> None:
        self.trace.append("send")
        if self.send_error is not None:
            raise self.send_error
        self.messages.append(message)


class FixedClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def make_service(
    processed: FakeProcessedStore,
    documents: FakeDocuments,
    queue: FakeQueue,
    *,
    embedding_model: str = EMBEDDING_MODEL,
) -> IndexingCoordinatorService:
    return IndexingCoordinatorService(
        processed,
        documents,
        lambda: IndexingCoordinatorUnitOfWork(documents, queue),
        embedding_model=embedding_model,
        clock=FixedClock(),
    )


def job(message_: Any) -> EmbedJob:
    body = message_.body
    assert isinstance(body, EmbedJob)
    return body
