"""C5 chat pipeline against the live local stack.

Uploads a Geneva-only indexed document, asks through the query BFF, and reads
the edge SSE stream. Alice (Geneva) gets a streamed cited answer; Bob (Zurich)
gets ``insufficientContext`` for the same selected file; cancel ends the stream
with the cancelled outcome. Every created document is archived in ``finally``.

Run after ``make up`` and ``make tf-apply`` with the local Keycloak passwords in
``local/.env.local``. The tests skip when the API, Keycloak, OpenSearch, or edge
service is unreachable; CI excludes the ``integration`` marker.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from local_stack import Stack

pytestmark = pytest.mark.integration

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "manual" / "pdfs"
GOLDEN_PDF = FIXTURE_DIR / "m7-c4-multisection.pdf"
GENEVA = "/acme/geneva"
DEFAULT_EDGE_BASE = "http://localhost:8081"
INDEXED_TIMEOUT_SECONDS = 180.0
STREAM_TIMEOUT_SECONDS = 60.0
QUESTION = "What does the Geneva custody ledger require?"


@pytest.fixture(scope="session")
def edge_base() -> str:
    base = (os.environ.get("RAG_EDGE_BASE_URL") or DEFAULT_EDGE_BASE).rstrip("/")
    try:
        httpx.get(f"{base}/", timeout=5.0)
    except httpx.HTTPError as exc:
        pytest.skip(f"edge service not available at {base} ({exc.__class__.__name__})")
    return base


def _upload_indexed(stack: Stack) -> str:
    data = GOLDEN_PDF.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    created = stack.request(
        "POST",
        "/documents",
        user="rita",
        json={
            "filename": f"c5-chat-{uuid4().hex[:12]}.pdf",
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
    stack.wait_for_indexed(payload["docId"], payload["version"], timeout=INDEXED_TIMEOUT_SECONDS)
    return str(payload["docId"])


def _archive(stack: Stack, doc_id: str) -> None:
    stack.request(
        "DELETE",
        f"/documents/{doc_id}",
        user="rita",
        json={"reasonCode": "TEST_CLEANUP"},
    )


def _ask(stack: Stack, user: str, file_ids: list[str]) -> dict[str, Any]:
    response = stack.request(
        "POST",
        "/questions",
        user=user,
        json={"question": QUESTION, "chatContext": [], "fileIds": file_ids},
    )
    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["streamUrl"] == f"/stream/{payload['msgId']}"
    return payload


def _read_stream(
    edge_base: str,
    token: str,
    msg_id: str,
) -> list[tuple[str | None, str, dict[str, Any]]]:
    events: list[tuple[str | None, str, dict[str, Any]]] = []
    headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
    with httpx.stream(
        "GET",
        f"{edge_base}/stream/{msg_id}",
        headers=headers,
        timeout=STREAM_TIMEOUT_SECONDS,
    ) as response:
        assert response.status_code == 200, response.read()
        entry_id: str | None = None
        event_type: str | None = None
        data_lines: list[str] = []
        for line in response.iter_lines():
            if line.startswith("id: "):
                entry_id = line[4:]
            elif line.startswith("event: "):
                event_type = line[7:]
            elif line.startswith("data: "):
                data_lines.append(line[6:])
            elif line == "" and event_type is not None:
                data = json.loads("\n".join(data_lines) or "{}")
                events.append((entry_id, event_type, data))
                if event_type == "final":
                    break
                entry_id, event_type, data_lines = None, None, []
    return events


def _final(events: list[tuple[str | None, str, dict[str, Any]]]) -> dict[str, Any]:
    return next(data for _, event_type, data in events if event_type == "final")


def _answer_audit(stack: Stack, msg_id: str) -> dict[str, Any]:
    at = datetime.now(UTC)
    key = f"audit/acme/{at:%Y/%m/%d}/{msg_id}/answer/1.json"
    return json.loads(stack.read_object(stack.settings.audit_bucket, key))


def _cancel(edge_base: str, token: str, msg_id: str) -> None:
    response = httpx.post(
        f"{edge_base}/stream/{msg_id}/cancel",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10.0,
    )
    assert response.status_code == 202, response.text


def test_alice_asks_with_a_selected_geneva_file_and_gets_a_cited_answer(
    stack: Stack,
    edge_base: str,
) -> None:
    doc_id = _upload_indexed(stack)
    try:
        accepted = _ask(stack, "alice", [doc_id])
        events = _read_stream(edge_base, stack.token("alice"), accepted["msgId"])
    finally:
        _archive(stack, doc_id)

    tokens = [data["text"] for _, kind, data in events if kind == "token"]
    citations = [data for _, kind, data in events if kind == "citation"]
    assert "".join(tokens).strip()
    assert citations
    assert citations[0]["n"] == 1
    assert citations[0]["chunkId"]
    assert _final(events)["outcome"] == "answered"


def test_bob_cannot_use_a_geneva_only_file_and_gets_insufficient_context(
    stack: Stack,
    edge_base: str,
) -> None:
    doc_id = _upload_indexed(stack)
    try:
        accepted = _ask(stack, "bob", [doc_id])
        events = _read_stream(edge_base, stack.token("bob"), accepted["msgId"])
    finally:
        _archive(stack, doc_id)

    assert not [data for _, kind, data in events if kind == "token"]
    assert not [data for _, kind, data in events if kind == "citation"]
    final = _final(events)
    assert final["outcome"] == "insufficientContext"
    # The stream contract carries the outcome; the audit carries the reason code.
    assert _answer_audit(stack, accepted["msgId"])["reasonCode"] == "NO_PASSAGES"


def test_stop_cancels_the_stream(stack: Stack, edge_base: str) -> None:
    doc_id = _upload_indexed(stack)
    try:
        accepted = _ask(stack, "alice", [doc_id])
        _cancel(edge_base, stack.token("alice"), accepted["msgId"])
        events = _read_stream(edge_base, stack.token("alice"), accepted["msgId"])
    finally:
        _archive(stack, doc_id)

    assert _final(events)["outcome"] == "cancelled"
