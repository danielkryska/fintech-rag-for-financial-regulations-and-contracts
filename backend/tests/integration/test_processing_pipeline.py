"""C2 processing pipeline against the live local stack.

Uploads use the same presigned flow as the browser. Each run gets a fresh
``docId`` so repeated runs never collide, and every created document is archived
in ``finally``. The retry case points a seeded quarantined version at an
already-uploaded M6 object, so no extra fixture copy is needed.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from boto3.dynamodb.types import TypeDeserializer
from local_stack import Stack

from rag.contracts.dtos import DocumentStatus, FileStatus, ProcessingStep
from rag.file_service.business.presign import build_object_key
from rag.file_service.models import ProcessingRecord

pytestmark = pytest.mark.integration

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "manual" / "pdfs"
M3_FIXTURE = FIXTURE_DIR / "m3-scanned-no-text.pdf"
M5_FIXTURE = FIXTURE_DIR / "m5-docx-renamed.pdf"
M6_FIXTURE = FIXTURE_DIR / "m6-pii-synthetic.pdf"
GENEVA = "/acme/geneva"
PROCESSED_TIMEOUT_SECONDS = 60.0
PII_PROCESSED_TIMEOUT_SECONDS = 120.0
QUARANTINE_TIMEOUT_SECONDS = 60.0
PII_LOG_TIMEOUT_SECONDS = 20.0

SEEDED_NAMES = ("Anna Beispiel", "Jean Dupont", "Mario Rossi", "Jan Nowak")
SEEDED_IBAN = "CH93 0076 2011 6238 5295 7"
SEEDED_AHV = "756.1234.5678.97"
SEEDED_EMAILS = (
    "anna.beispiel@example.test",
    "jean.dupont@example.test",
    "mario.rossi@example.test",
    "jan.nowak@example.test",
)
SEEDED_PHONES = (
    "+41 44 000 00 00",
    "+33 1 00 00 00 00",
    "+39 02 0000 0000",
    "+48 22 000 00 00",
)
SEEDED_BIRTH_DATE = "01.02.1980"
SEEDED_VALUES = (
    *SEEDED_NAMES,
    SEEDED_IBAN,
    SEEDED_AHV,
    *SEEDED_EMAILS,
    *SEEDED_PHONES,
    SEEDED_BIRTH_DATE,
)
SEEDED_PLACEHOLDER_TYPES = ("Person", "Iban", "Ahv", "Email", "Phone", "BirthDate")
_DESERIALIZER = TypeDeserializer()


def _row(item: dict[str, Any]) -> dict[str, Any]:
    return {name: _DESERIALIZER.deserialize(value) for name, value in item.items()}


def _wait_for_processing_record(
    stack: Stack,
    doc_id: str,
    version: int,
    *,
    timeout: float = 15.0,
) -> ProcessingRecord | None:
    """The temp-registration worker sets PROCESSED before the orchestrator sees PROMOTE."""
    deadline = time.monotonic() + timeout
    record: ProcessingRecord | None = None
    while time.monotonic() < deadline:
        record = stack.processing_record(doc_id, version)
        if record is not None and record.status is FileStatus.PROCESSED:
            return record
        time.sleep(0.5)
    return record


def _pii_log_messages(stack: Stack, doc_id: str, start_ms: int) -> list[str]:
    deadline = time.monotonic() + PII_LOG_TIMEOUT_SECONDS
    messages: list[str] = []
    while time.monotonic() < deadline:
        events = [
            event
            for group in (stack.pii_log_group, stack.pii_ecs_log_group)
            for event in stack.log_events(group, start_ms=start_ms)
        ]
        messages = [
            str(event.get("message", ""))
            for event in events
            if doc_id in str(event.get("message", ""))
        ]
        if any("redaction_counts" in message for message in messages):
            return messages
        time.sleep(1)
    return messages


def _upload(stack: Stack, fixture: Path, filename: str) -> tuple[str, bytes, str]:
    data = fixture.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    created = stack.request(
        "POST",
        "/documents",
        user="rita",
        json={
            "filename": filename,
            "sizeBytes": len(data),
            "sha256": sha256,
            "mime": "application/pdf",
            "aclGroups": [GENEVA],
            "docClass": "general",
        },
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    upload = httpx.put(
        payload["uploadUrl"],
        content=data,
        headers={"Content-Type": "application/pdf", "x-amz-meta-sha256": sha256},
        timeout=30.0,
    )
    assert upload.status_code == 200, upload.text
    return payload["docId"], data, sha256


def _archive(stack: Stack, doc_id: str) -> None:
    stack.request(
        "DELETE",
        f"/documents/{doc_id}",
        user="rita",
        json={"reasonCode": "TEST_CLEANUP"},
    )


def _wait(
    stack: Stack,
    doc_id: str,
    status: str,
    *,
    timeout: float,
) -> dict[str, object]:
    started = time.monotonic()
    try:
        return stack.wait_for_document(doc_id, "rita", status, timeout=timeout)
    except AssertionError as exc:
        elapsed = time.monotonic() - started
        raise AssertionError(f"{exc} (waited {elapsed:.1f}s)") from exc


def _wait_in(
    stack: Stack,
    doc_id: str,
    statuses: frozenset[str],
    *,
    timeout: float,
) -> dict[str, object]:
    started = time.monotonic()
    try:
        return stack.wait_for_document_in(doc_id, "rita", statuses, timeout=timeout)
    except AssertionError as exc:
        elapsed = time.monotonic() - started
        raise AssertionError(f"{exc} (waited {elapsed:.1f}s)") from exc


def _assert_processing_complete(
    stack: Stack,
    doc_id: str,
    document: dict[str, Any],
) -> None:
    record = _wait_for_processing_record(stack, doc_id, int(document["version"]))
    assert record is not None
    assert record.status is FileStatus.PROCESSED
    assert ProcessingStep.REDACT in record.completed_steps
    assert ProcessingStep.PROMOTE in record.completed_steps

    audit_key = f"audit/acme/redaction/{doc_id}-v{int(document['version'])}.json"
    audit = json.loads(stack.read_object(stack.settings.audit_bucket, audit_key).decode("utf-8"))
    assert audit["stage"] == "redaction"
    assert audit["docId"] == doc_id
    assert audit["docVersion"] == int(document["version"])
    assert audit["counts"]["inReview"] == 0
    assert audit["counts"]["Person"] > 0
    serialized_audit = json.dumps(audit, ensure_ascii=False)
    for raw in SEEDED_VALUES:
        assert raw not in serialized_audit, raw


def _assert_processed_chunks(
    stack: Stack,
    doc_id: str,
    document: dict[str, Any],
) -> None:
    processed_key = f"processed/{document['tenant']}/{doc_id}/v{document['version']}/chunks.json"
    chunk_text = stack.read_object(stack.settings.processed_bucket, processed_key).decode("utf-8")
    for raw in SEEDED_VALUES:
        assert raw not in chunk_text, raw
    for entity_type in SEEDED_PLACEHOLDER_TYPES:
        assert re.search(rf"<{entity_type}_\d+>", chunk_text), entity_type


def _assert_encrypted_registry(stack: Stack, document: dict[str, Any]) -> None:
    items = stack.scan_pii_items()
    serialized_items = json.dumps(items, ensure_ascii=False)
    for raw in SEEDED_VALUES:
        assert raw not in serialized_items, raw
    entity_items = [
        item for item in items if str(item.get("SK", {}).get("S", "")).startswith("ENTITY#")
    ]
    assert entity_items
    repository = stack.pii_registry()
    plaintexts: set[str] = set()
    for item in entity_items:
        entity_id = str(_row(item)["entityId"])
        plaintext = asyncio.run(repository.get_plaintext(str(document["tenant"]), entity_id))
        if plaintext is not None:
            plaintexts.add(plaintext)
    for name in SEEDED_NAMES:
        assert any(name in plaintext for plaintext in plaintexts), name
    for exact in (
        SEEDED_IBAN,
        SEEDED_AHV,
        *SEEDED_EMAILS,
        *SEEDED_PHONES,
        SEEDED_BIRTH_DATE,
    ):
        assert exact in plaintexts, exact


def _assert_no_pii_in_logs(stack: Stack, doc_id: str, started_ms: int) -> None:
    log_messages = _pii_log_messages(stack, doc_id, started_ms)
    assert log_messages
    assert any("redaction_counts" in message for message in log_messages)
    for raw in SEEDED_VALUES:
        assert all(raw not in message for message in log_messages), raw


def test_pii_pdf_reaches_processed_with_placeholders_and_an_encrypted_registry(
    stack: Stack,
) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    started_ms = int(time.time() * 1000) - 1000
    stack.clear_pii_registry()
    try:
        doc_id, _, _ = _upload(stack, M6_FIXTURE, f"m6-{marker}.pdf")
        started = time.monotonic()
        document = _wait_in(
            stack,
            doc_id,
            frozenset({"PROCESSED", "INDEXED"}),
            timeout=PII_PROCESSED_TIMEOUT_SECONDS,
        )
        elapsed = time.monotonic() - started

        assert document["reasonCode"] is None
        assert document["currentStep"] is None
        assert document["attempts"] >= 1
        _assert_processing_complete(stack, doc_id, document)
        _assert_processed_chunks(stack, doc_id, document)
        _assert_encrypted_registry(stack, document)
        _assert_no_pii_in_logs(stack, doc_id, started_ms)
        print(f"\ntime-to-PROCESSED={elapsed:.1f}s", flush=True)
    finally:
        if doc_id is not None:
            _archive(stack, doc_id)


def test_a_docx_renamed_to_pdf_is_quarantined_as_unsupported(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    try:
        doc_id, _, _ = _upload(stack, M5_FIXTURE, f"m5-{marker}.pdf")
        document = _wait(stack, doc_id, "QUARANTINED", timeout=QUARANTINE_TIMEOUT_SECONDS)

        assert document["reasonCode"] == "UNSUPPORTED_FORMAT_V1"
        assert document["currentStep"] is None
    finally:
        if doc_id is not None:
            _archive(stack, doc_id)


def test_retrying_a_registration_failure_is_a_conflict(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    try:
        doc_id, _, _ = _upload(stack, M5_FIXTURE, f"m5-retry-{marker}.pdf")
        document = _wait(stack, doc_id, "QUARANTINED", timeout=QUARANTINE_TIMEOUT_SECONDS)
        assert document["reasonCode"] == "UNSUPPORTED_FORMAT_V1"

        response = stack.request("POST", f"/documents/{doc_id}/retry", user="rita")

        assert response.status_code == 409, response.text
        assert response.json()["errorCode"] == "CONFLICT"
    finally:
        if doc_id is not None:
            _archive(stack, doc_id)


def test_retrying_the_same_scanned_document_requarantines_at_the_next_attempt(
    stack: Stack,
) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    try:
        doc_id, _, _ = _upload(stack, M3_FIXTURE, f"m3-{marker}.pdf")
        first = _wait(stack, doc_id, "QUARANTINED", timeout=QUARANTINE_TIMEOUT_SECONDS)
        assert first["reasonCode"] == "OCR_REQUIRED_V1"
        first_attempts = first["attempts"]

        response = stack.request("POST", f"/documents/{doc_id}/retry", user="rita")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["status"] == "EXTRACTING"
        assert payload["attempts"] == first_attempts + 1

        second = _wait(stack, doc_id, "QUARANTINED", timeout=QUARANTINE_TIMEOUT_SECONDS)
        assert second["reasonCode"] == "OCR_REQUIRED_V1"
        assert second["currentStep"] is None
        assert second["attempts"] == first_attempts + 1
        print(
            f"\nsame-doc-retry attempt {first_attempts} -> {second['attempts']} "
            f"status={second['status']} reason={second['reasonCode']}",
            flush=True,
        )
    finally:
        if doc_id is not None:
            _archive(stack, doc_id)


def test_retry_of_a_quarantined_m6_backed_version_reaches_processed(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    donor_id: str | None = None
    retry_id: str | None = None
    try:
        donor_filename = f"m6-donor-{marker}.pdf"
        donor_id, data, sha256 = _upload(stack, M6_FIXTURE, donor_filename)
        now = datetime.now(UTC)
        record = stack.seed_document(
            filename=f"m6-retry-{marker}.pdf",
            acl_groups=(GENEVA,),
            status=DocumentStatus.QUARANTINED,
            object_key=build_object_key(
                tenant="acme",
                doc_id=donor_id,
                version=1,
                filename=donor_filename,
            ),
            size_bytes=len(data),
            sha256=sha256,
            reason_code="PDF_UNREADABLE_V1",
            attempts=1,
            started_at=now,
        )
        retry_id = record.doc_id
        stack.seed_processing_record(
            ProcessingRecord(
                doc_id=retry_id,
                version=1,
                tenant="acme",
                status=FileStatus.QUARANTINED,
                current_step=None,
                completed_steps=(ProcessingStep.REGISTER,),
                attempts=1,
                started_at=now,
                updated_at=now,
                completed_at=now,
                reason_code="PDF_UNREADABLE_V1",
            )
        )

        response = stack.request("POST", f"/documents/{retry_id}/retry", user="rita")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["status"] == "EXTRACTING"
        assert payload["currentStep"] == "EXTRACT"
        assert payload["attempts"] == 2

        started = time.monotonic()
        document = _wait_in(
            stack,
            retry_id,
            frozenset({"PROCESSED", "INDEXED"}),
            timeout=PROCESSED_TIMEOUT_SECONDS,
        )
        elapsed = time.monotonic() - started

        assert elapsed < PROCESSED_TIMEOUT_SECONDS
        assert document["reasonCode"] is None
        assert document["currentStep"] is None
        print(f"\nretry-time-to-PROCESSED={elapsed:.1f}s", flush=True)
    finally:
        for doc_id in (retry_id, donor_id):
            if doc_id is not None:
                _archive(stack, doc_id)
