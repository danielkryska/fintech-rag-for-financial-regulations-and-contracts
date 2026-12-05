"""C2 processing pipeline against the live local stack.

Uploads use the same presigned flow as the browser. Each run gets a fresh
``docId`` so repeated runs never collide, and every created document is archived
in ``finally``. The retry case points a seeded quarantined version at an
already-uploaded M6 object, so no extra fixture copy is needed.
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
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
QUARANTINE_TIMEOUT_SECONDS = 60.0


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


def test_uploaded_text_pdf_reaches_processed_within_sixty_seconds(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    try:
        doc_id, _, _ = _upload(stack, M6_FIXTURE, f"m6-{marker}.pdf")
        started = time.monotonic()
        document = _wait(stack, doc_id, "PROCESSED", timeout=PROCESSED_TIMEOUT_SECONDS)
        elapsed = time.monotonic() - started

        assert elapsed < PROCESSED_TIMEOUT_SECONDS
        assert document["reasonCode"] is None
        assert document["currentStep"] is None
        assert document["attempts"] >= 1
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
        document = _wait(stack, retry_id, "PROCESSED", timeout=PROCESSED_TIMEOUT_SECONDS)
        elapsed = time.monotonic() - started

        assert elapsed < PROCESSED_TIMEOUT_SECONDS
        assert document["reasonCode"] is None
        assert document["currentStep"] is None
        print(f"\nretry-time-to-PROCESSED={elapsed:.1f}s", flush=True)
    finally:
        for doc_id in (retry_id, donor_id):
            if doc_id is not None:
                _archive(stack, doc_id)
