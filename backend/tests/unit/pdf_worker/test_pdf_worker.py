from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from pdf_worker_fakes import (
    CharTokenCounter,
    FakeExtractStore,
    FakeQueue,
    FakeRawDocuments,
    job_body,
    message,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import ProcessingStep, StepDone
from rag.pdf_worker.business import worker as worker_module
from rag.pdf_worker.business.extraction import OcrRequired, PdfEncrypted, PdfUnreadable
from rag.pdf_worker.business.worker import PdfWorker, extract_object_key
from rag.pdf_worker.models import PageLayout, ParsedDocument, TextBlock
from rag.pdf_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.pdf_worker.uow import PdfWorkerUnitOfWork

OUTPUT_KEY = "extract/doc-1/1/chunks.json"
LONG_BODY = "this is ordinary body text that keeps the median at ten points"


def _document() -> ParsedDocument:
    return ParsedDocument(
        pages=(
            PageLayout(
                number=1,
                blocks=(
                    TextBlock(1, 10.0, "1 Introduction", 20.0, bold=False),
                    TextBlock(1, 30.0, LONG_BODY, 10.0, bold=False),
                ),
                text_char_count=100,
            ),
        )
    )


def _worker(  # noqa: PLR0913 - a test fixture builder
    monkeypatch: pytest.MonkeyPatch,
    raw: FakeRawDocuments,
    store: FakeExtractStore,
    queue: FakeQueue,
    *,
    document: ParsedDocument | None = None,
    error: Exception | None = None,
) -> PdfWorker:
    def fake_extract(data: bytes) -> ParsedDocument:
        if error is not None:
            raise error
        return document or _document()

    monkeypatch.setattr(worker_module, "extract_document", fake_extract)
    return PdfWorker(
        raw,
        store,
        lambda: PdfWorkerUnitOfWork(store, queue),
        counter=CharTokenCounter(),
    )


def _step_done(queue: FakeQueue) -> StepDone:
    assert len(queue.messages) == 1
    body = queue.messages[0].body
    assert isinstance(body, StepDone)
    return body


def test_success_writes_chunks_and_emits_step_done(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = FakeRawDocuments(b"%PDF-1.4")
    store = FakeExtractStore()
    queue = FakeQueue()
    worker = _worker(monkeypatch, raw, store, queue)

    asyncio.run(worker.handle_message(message(job_body())))

    assert raw.calls == ["raw/acme/doc-1/1/policy.pdf"]
    assert list(store.puts) == [OUTPUT_KEY]
    payload = json.loads(store.puts[OUTPUT_KEY])
    assert payload["docId"] == "doc-1"
    assert payload["version"] == 1
    assert payload["tenant"] == "acme"
    assert payload["chunkCount"] == 1

    outgoing = queue.messages[0]
    assert outgoing.queue == ORCHESTRATOR_QUEUE
    assert outgoing.group_id == "doc-1"
    assert outgoing.dedup_id == "doc-1:v1:EXTRACT:attempt:1"
    assert outgoing.attributes["Authorization"] == "Bearer ingest-token"
    event = _step_done(queue)
    assert event.step is ProcessingStep.EXTRACT
    assert event.outcome == "succeeded"
    assert event.reasonCode is None
    assert event.outputKey == OUTPUT_KEY


@pytest.mark.parametrize(
    ("error", "reason_code"),
    [
        (PdfEncrypted(), "PDF_ENCRYPTED"),
        (OcrRequired(), "OCR_REQUIRED_V1"),
        (PdfUnreadable(), "PDF_UNREADABLE_V1"),
    ],
)
def test_extraction_failure_emits_a_failed_step_done(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    reason_code: str,
) -> None:
    store = FakeExtractStore()
    queue = FakeQueue()
    worker = _worker(monkeypatch, FakeRawDocuments(b"%PDF-1.4"), store, queue, error=error)

    asyncio.run(worker.handle_message(message(job_body())))

    assert store.puts == {}
    event = _step_done(queue)
    assert event.outcome == "failed"
    assert event.reasonCode == reason_code
    assert event.outputKey is None


def test_missing_source_object_emits_object_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = FakeRawDocuments(error=PermanentError(ErrorCode.NOT_FOUND, "gone"))
    store = FakeExtractStore()
    queue = FakeQueue()
    worker = _worker(monkeypatch, raw, store, queue)

    asyncio.run(worker.handle_message(message(job_body())))

    assert store.puts == {}
    assert _step_done(queue).reasonCode == "OBJECT_MISSING"


def test_redelivery_with_existing_output_does_not_reparse(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = FakeRawDocuments(b"%PDF-1.4")
    store = FakeExtractStore(existing=[OUTPUT_KEY])
    queue = FakeQueue()

    def unexpected_extract(data: bytes) -> Any:
        raise AssertionError("the PDF must not be parsed again")

    monkeypatch.setattr(worker_module, "extract_document", unexpected_extract)
    worker = PdfWorker(
        raw,
        store,
        lambda: PdfWorkerUnitOfWork(store, queue),
        counter=CharTokenCounter(),
    )

    asyncio.run(worker.handle_message(message(job_body())))

    assert raw.calls == []
    assert store.puts == {}
    event = _step_done(queue)
    assert event.outcome == "succeeded"
    assert event.outputKey == OUTPUT_KEY


def test_transient_storage_failure_propagates_without_a_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeExtractStore(put_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"))
    queue = FakeQueue()
    worker = _worker(monkeypatch, FakeRawDocuments(b"%PDF-1.4"), store, queue)

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))

    assert queue.messages == []
    assert store.puts == {}


def test_transient_source_failure_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = FakeRawDocuments(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "s3"))
    worker = _worker(monkeypatch, raw, FakeExtractStore(), FakeQueue())

    with pytest.raises(TransientError):
        asyncio.run(worker.handle_message(message(job_body())))


def test_a_permanent_source_failure_that_is_not_missing_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = FakeRawDocuments(error=PermanentError(ErrorCode.VALIDATION_FAILED, "unexpected"))
    queue = FakeQueue()
    worker = _worker(monkeypatch, raw, FakeExtractStore(), queue)

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body())))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED
    assert queue.messages == []


def test_a_non_extract_job_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _worker(monkeypatch, FakeRawDocuments(b"x"), FakeExtractStore(), FakeQueue())

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body(step="REGISTER"))))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_step_done_dedup_id_changes_with_the_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FakeExtractStore(existing=[OUTPUT_KEY])
    queue = FakeQueue()
    worker = _worker(monkeypatch, FakeRawDocuments(b"%PDF-1.4"), store, queue)

    asyncio.run(worker.handle_message(message(job_body(attempt=1))))
    asyncio.run(worker.handle_message(message(job_body(attempt=2))))

    assert [sent.dedup_id for sent in queue.messages] == [
        "doc-1:v1:EXTRACT:attempt:1",
        "doc-1:v1:EXTRACT:attempt:2",
    ]


def test_output_key_follows_the_pipeline_convention() -> None:
    assert extract_object_key("doc-42", 3) == "extract/doc-42/3/chunks.json"
