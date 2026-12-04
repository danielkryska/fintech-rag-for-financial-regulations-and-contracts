from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from rag.commons.uow import AuditEntry, UnitOfWork
from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingStep
from rag.orchestrator.models import DocumentInfo, ProcessingRecord
from rag.orchestrator.repositories.audit import AuditRepository
from rag.orchestrator.repositories.documents import ProcessingDocumentsRepository
from rag.orchestrator.repositories.processing import ProcessingRepository
from rag.orchestrator.repositories.quarantine import QuarantineRepository

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


def _key(doc_id: str, version: int) -> str:
    return f"{doc_id}#{version}"


def make_document(**overrides: Any) -> DocumentInfo:
    values: dict[str, Any] = {
        "doc_id": "doc-1",
        "version": 1,
        "tenant": "acme",
        "filename": "policy.pdf",
        "object_key": "raw/acme/doc-1/1/policy.pdf",
        "status": DocumentStatus.REGISTERED,
        "archived": False,
    }
    values.update(overrides)
    return DocumentInfo(**values)


def make_record(**overrides: Any) -> ProcessingRecord:
    values: dict[str, Any] = {
        "doc_id": "doc-1",
        "version": 1,
        "tenant": "acme",
        "status": FileStatus.EXTRACTING,
        "current_step": ProcessingStep.EXTRACT,
        "completed_steps": (ProcessingStep.REGISTER,),
        "attempts": 1,
        "started_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return ProcessingRecord(**values)


def step_done_body(  # noqa: PLR0913 - a test body builder
    *,
    doc_id: str = "doc-1",
    version: int = 1,
    step: str = "EXTRACT",
    outcome: str = "succeeded",
    reason_code: str | None = None,
    output_key: str | None = None,
) -> str:
    return json.dumps(
        {
            "docId": doc_id,
            "version": version,
            "step": step,
            "outcome": outcome,
            "reasonCode": reason_code,
            "outputKey": output_key,
        }
    )


class FixedDateTime:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class FakeProcessing(ProcessingRepository):
    def __init__(self, records: list[ProcessingRecord] | None = None) -> None:
        self.records = {_key(record.doc_id, record.version): record for record in records or []}
        self.created: list[ProcessingRecord] = []
        self.create_calls = 0
        self.quarantined: list[tuple[str, str]] = []
        self.completed: list[str] = []

    async def create(self, record: ProcessingRecord) -> bool:
        self.create_calls += 1
        key = _key(record.doc_id, record.version)
        if key in self.records:
            return False
        self.records[key] = record
        self.created.append(record)
        return True

    async def get(self, doc_id: str, version: int) -> ProcessingRecord | None:
        return self.records.get(_key(doc_id, version))

    async def advance(
        self,
        record: ProcessingRecord,
        *,
        expected_step: ProcessingStep,
        next_step: ProcessingStep,
        next_status: FileStatus,
        at: datetime,
    ) -> bool:
        current = self.records.get(_key(record.doc_id, record.version))
        if (
            current is None
            or current.current_step is not expected_step
            or current.status is FileStatus.QUARANTINED
        ):
            return False
        self.records[_key(record.doc_id, record.version)] = replace(
            current,
            status=next_status,
            current_step=next_step,
            completed_steps=(*current.completed_steps, expected_step),
            attempts=1,
            updated_at=at,
            completed_at=None,
            reason_code=None,
        )
        return True

    async def mark_quarantined(
        self,
        record: ProcessingRecord,
        *,
        expected_step: ProcessingStep,
        reason_code: str,
        at: datetime,
    ) -> bool:
        current = self.records.get(_key(record.doc_id, record.version))
        if (
            current is None
            or current.current_step is not expected_step
            or current.status is FileStatus.QUARANTINED
        ):
            return False
        self.records[_key(record.doc_id, record.version)] = replace(
            current,
            status=FileStatus.QUARANTINED,
            current_step=None,
            reason_code=reason_code,
            updated_at=at,
            completed_at=at,
        )
        self.quarantined.append((record.doc_id, reason_code))
        return True

    async def mark_completed(
        self,
        record: ProcessingRecord,
        *,
        expected_step: ProcessingStep,
        at: datetime,
    ) -> bool:
        current = self.records.get(_key(record.doc_id, record.version))
        if (
            current is None
            or current.current_step is not expected_step
            or current.status is FileStatus.QUARANTINED
        ):
            return False
        self.records[_key(record.doc_id, record.version)] = replace(
            current,
            status=FileStatus.PROCESSED,
            current_step=None,
            completed_steps=(*current.completed_steps, expected_step),
            updated_at=at,
            completed_at=at,
        )
        self.completed.append(record.doc_id)
        return True


@dataclass
class ProcessingUpdate:
    document: DocumentInfo
    status: FileStatus
    current_step: ProcessingStep | None
    attempts: int
    started_at: datetime
    at: datetime


class FakeDocuments(ProcessingDocumentsRepository):
    def __init__(self, documents: list[DocumentInfo] | None = None) -> None:
        self.documents = {_key(doc.doc_id, doc.version): doc for doc in documents or []}
        self.updates: list[ProcessingUpdate] = []
        self.quarantines: list[tuple[str, str]] = []
        self.error: Exception | None = None

    async def get(self, doc_id: str, version: int) -> DocumentInfo | None:
        if self.error is not None:
            raise self.error
        return self.documents.get(_key(doc_id, version))

    async def apply_processing(  # noqa: PLR0913 - mirrors the repository signature
        self,
        document: DocumentInfo,
        *,
        status: FileStatus,
        current_step: ProcessingStep | None,
        attempts: int,
        started_at: datetime,
        at: datetime,
    ) -> bool:
        self.updates.append(
            ProcessingUpdate(
                document=document,
                status=status,
                current_step=current_step,
                attempts=attempts,
                started_at=started_at,
                at=at,
            )
        )
        return True

    async def mark_quarantined(
        self,
        document: DocumentInfo,
        *,
        reason_code: str,
        at: datetime,
    ) -> bool:
        self.quarantines.append((document.doc_id, reason_code))
        return True


@dataclass
class QuarantineCall:
    document: DocumentInfo
    reason_code: str
    at: datetime


class FakeQuarantine(QuarantineRepository):
    def __init__(self, *, error: Exception | None = None) -> None:
        self.calls: list[QuarantineCall] = []
        self.error = error

    async def store(
        self,
        document: DocumentInfo,
        *,
        reason_code: str,
        at: datetime,
    ) -> None:
        self.calls.append(QuarantineCall(document, reason_code, at))
        if self.error is not None:
            raise self.error


class RecordingUnitOfWork(UnitOfWork):
    def __init__(self) -> None:
        super().__init__()
        self.commits = 0
        self.rollbacks = 0

    async def _commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1
        await super().rollback()


@dataclass
class RecordingQueue:
    messages: list[Any] = field(default_factory=list)
    error: Exception | None = None

    async def send(self, message: Any) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


class RecordingAudit(AuditRepository):
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    async def write(self, entry: AuditEntry) -> None:
        self.entries.append(entry)


def client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "synthetic"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "Operation",
    )


class FakeClient:
    def __init__(
        self,
        *,
        get_response: dict[str, Any] | None = None,
        get_error: Exception | None = None,
        put_error: Exception | None = None,
        update_error: Exception | None = None,
        copy_error: Exception | None = None,
    ) -> None:
        self.get_response = get_response or {}
        self.get_error = get_error
        self.put_error = put_error
        self.update_error = update_error
        self.copy_error = copy_error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_item", kwargs))
        if self.get_error is not None:
            raise self.get_error
        return self.get_response

    async def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_item", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("update_item", kwargs))
        if self.update_error is not None:
            raise self.update_error
        return {}

    async def copy_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("copy_object", kwargs))
        if self.copy_error is not None:
            raise self.copy_error
        return {}

    async def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}

    async def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("send_message", kwargs))
        if self.put_error is not None:
            raise self.put_error
        return {}


class FakeSession:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeClient:
        return self._client
