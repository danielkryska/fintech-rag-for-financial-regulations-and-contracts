from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import DocumentStatus
from rag.temp_reg_worker.models import DocumentInfo
from rag.temp_reg_worker.repositories.artifacts import ProcessedArtifactRepository
from rag.temp_reg_worker.repositories.audit import PromotionAuditRepository, audit_key
from rag.temp_reg_worker.repositories.documents import ProcessingDocumentsRepository
from rag.temp_reg_worker.repositories.events import ProcessedEventRepository
from rag.temp_reg_worker.repositories.queue import OrchestratorQueueRepository

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
SOURCE_KEY = "pii/doc-1/1/chunks.json"
CHUNKS_KEY = "processed/acme/doc-1/v1/chunks.json"
MANIFEST_KEY = "processed/acme/doc-1/v1/manifest.json"


def make_document(**overrides: Any) -> DocumentInfo:
    values: dict[str, Any] = {
        "doc_id": "doc-1",
        "version": 1,
        "tenant": "acme",
        "acl_groups": ("/acme/geneva", "/acme/risk"),
        "doc_class": "regulated",
        "status": DocumentStatus.REDACTING,
        "archived": False,
    }
    values.update(overrides)
    return DocumentInfo(**values)


def chunks_payload(
    *,
    doc_id: str = "doc-1",
    version: int = 1,
    tenant: str = "acme",
    chunk_count: int | None = None,
    texts: tuple[str, ...] = ("First child text.", "Second child text."),
) -> bytes:
    chunks: list[dict[str, Any]] = [
        {
            "id": "0123456789abcdef",
            "docId": doc_id,
            "version": version,
            "sectionPath": ["1 Introduction"],
            "part": 0,
            "partCount": len(texts) + 1,
            "isParent": True,
            "parentId": None,
            "prevId": None,
            "nextId": None,
            "pageStart": 1,
            "pageEnd": 2,
            "text": "The parent section text.",
        }
    ]
    for index, text in enumerate(texts, start=1):
        chunks.append(
            {
                "id": f"{index:016x}",
                "docId": doc_id,
                "version": version,
                "sectionPath": ["1 Introduction"],
                "part": index,
                "partCount": len(texts) + 1,
                "isParent": False,
                "parentId": "0123456789abcdef",
                "prevId": None,
                "nextId": None,
                "pageStart": 1,
                "pageEnd": 2,
                "text": text,
            }
        )
    payload = {
        "docId": doc_id,
        "version": version,
        "tenant": tenant,
        "chunkCount": len(texts) if chunk_count is None else chunk_count,
        "chunks": chunks,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def job_body(  # noqa: PLR0913 - a test body builder
    *,
    doc_id: str = "doc-1",
    version: int = 1,
    tenant: str = "acme",
    step: str = "PROMOTE",
    source_key: str = SOURCE_KEY,
    attempt: int = 1,
) -> str:
    return json.dumps(
        {
            "docId": doc_id,
            "version": version,
            "tenant": tenant,
            "step": step,
            "sourceKey": source_key,
            "attempt": attempt,
        }
    )


def message(body: str, *, token: str | None = "ingest-token") -> IncomingMessage:  # noqa: S107
    attributes = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=body,
        attributes=attributes,
    )


def _key(doc_id: str, version: int) -> tuple[str, int]:
    return doc_id, version


class FakeDocuments(ProcessingDocumentsRepository):
    def __init__(self, documents: list[DocumentInfo] | None = None) -> None:
        self.records = {_key(doc.doc_id, doc.version): doc for doc in documents or []}
        self.marked: list[tuple[str, int]] = []
        self.get_error: Exception | None = None
        self.conditional_fails = False

    async def get(self, doc_id: str, version: int) -> DocumentInfo | None:
        if self.get_error is not None:
            raise self.get_error
        return self.records.get(_key(doc_id, version))

    async def mark_processed(self, document: DocumentInfo, *, at: datetime) -> bool:
        if self.conditional_fails:
            return False
        key = _key(document.doc_id, document.version)
        current = self.records.get(key)
        if current is None or current.archived or current.status is DocumentStatus.QUARANTINED:
            return False
        self.records[key] = replace(current, status=DocumentStatus.PROCESSED)
        self.marked.append(key)
        return True


class FakeArtifacts(ProcessedArtifactRepository):
    def __init__(
        self,
        sources: dict[str, bytes] | None = None,
        *,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
    ) -> None:
        self.sources = dict(sources or {})
        self.processed: dict[str, bytes] = {}
        self.get_error = get_error
        self.put_error = put_error
        self.gets: list[str] = []
        self.puts: list[str] = []

    async def get_source(self, object_key: str) -> bytes:
        self.gets.append(object_key)
        if self.get_error is not None:
            raise self.get_error
        if object_key not in self.sources:
            raise PermanentError(ErrorCode.NOT_FOUND, "missing")
        return self.sources[object_key]

    async def put_processed(self, object_key: str, body: bytes) -> None:
        if self.put_error is not None:
            raise self.put_error
        self.processed[object_key] = body
        self.puts.append(object_key)


class FakeAudit(PromotionAuditRepository):
    def __init__(self, existing: tuple[tuple[str, str, int], ...] = ()) -> None:
        self.keys = {audit_key(*item) for item in existing}
        self.entries: list[Any] = []
        self.exists_error: Exception | None = None
        self.write_error: Exception | None = None

    async def exists(self, tenant: str, doc_id: str, version: int) -> bool:
        if self.exists_error is not None:
            raise self.exists_error
        return audit_key(tenant, doc_id, version) in self.keys

    async def write(self, entry: Any) -> None:
        if self.write_error is not None:
            raise self.write_error
        self.keys.add(audit_key(entry.tenant, entry.doc_id, entry.doc_version))
        self.entries.append(entry)


class FakeEvents(ProcessedEventRepository):
    def __init__(self, *, publish_error: Exception | None = None, fail_times: int = 0) -> None:
        self.events: list[Any] = []
        self.publish_error = publish_error
        self.fail_times = fail_times

    async def publish(self, event: Any) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise self.publish_error or TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "bus",
            )
        if self.publish_error is not None:
            raise self.publish_error
        self.events.append(event)


class FakeQueue(OrchestratorQueueRepository):
    def __init__(self, *, send_error: Exception | None = None) -> None:
        self.messages: list[Any] = []
        self.send_error = send_error

    async def send(self, message: Any) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.messages.append(message)


class FixedClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now
