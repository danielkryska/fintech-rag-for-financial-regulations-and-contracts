"""C1 live flow against the local stack: auth, ACL isolation, CRUD, and search.

Every request mints a fresh Keycloak token (see ``Stack.token`` for the MiniStack
authorizer-cache workaround). Assertions cover the step-11 scenarios that need
the real API Gateway, Lambda, DynamoDB, S3, OpenSearch, and Keycloak directory.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx
import pytest
from local_stack import SYNTHETIC_PDF, Stack, sha256_hex

from rag.file_service.models import DocumentRecord

pytestmark = pytest.mark.integration

GENEVA = "/acme/geneva"
ZURICH = "/acme/zurich"
# Registration is a transient state now that C2 advances the version through the pipeline.
POST_REGISTRATION = frozenset(
    {"REGISTERED", "EXTRACTING", "REDACTING", "PROCESSED", "INDEXING", "INDEXED"}
)


def _create_body(  # noqa: PLR0913 - one contract body's fields
    *,
    filename: str,
    size_bytes: int = len(SYNTHETIC_PDF),
    sha256: str | None = None,
    mime: str = "application/pdf",
    acl_groups: tuple[str, ...] = (GENEVA,),
    doc_class: str = "regulated",
) -> dict[str, Any]:
    return {
        "filename": filename,
        "sizeBytes": size_bytes,
        "sha256": sha256 or sha256_hex(SYNTHETIC_PDF),
        "mime": mime,
        "aclGroups": list(acl_groups),
        "docClass": doc_class,
    }


def _tamper_signature(token: str) -> str:
    """Change the first signature byte; a padding-only edit might still verify."""
    header, payload, signature = token.split(".")
    replacement = "A" if signature[0] != "A" else "B"
    return f"{header}.{payload}.{replacement}{signature[1:]}"


def _upload(upload_url: str) -> None:
    sha256 = sha256_hex(SYNTHETIC_PDF)
    response = httpx.put(
        upload_url,
        content=SYNTHETIC_PDF,
        headers={"Content-Type": "application/pdf", "x-amz-meta-sha256": sha256},
        timeout=30.0,
    )
    assert response.status_code == 200, response.text


def test_health_is_open_and_documents_require_a_token(stack: Stack) -> None:
    health = stack.request("GET", "/health")
    anonymous = stack.request("GET", "/documents")

    assert health.status_code == 200
    assert anonymous.status_code == 401


def test_valid_token_lists_and_a_changed_signature_is_forbidden(stack: Stack) -> None:
    valid = stack.request("GET", "/documents", user="rita")
    tampered = _tamper_signature(stack.token("rita"))
    rejected = stack.request("GET", "/documents", token=tampered)

    assert valid.status_code == 200
    assert rejected.status_code == 403


def test_alice_and_bob_are_isolated_by_directory_acls(
    stack: Stack,
    seeded_documents: Callable[..., DocumentRecord],
) -> None:
    marker = uuid4().hex[:12]
    geneva = seeded_documents(
        filename=f"zz-acl-{marker}-geneva.pdf",
        acl_groups=(GENEVA,),
    )
    zurich = seeded_documents(
        filename=f"zz-acl-{marker}-zurich.pdf",
        acl_groups=(ZURICH,),
    )

    # Wait for both writes to be visible before asserting isolation, so an
    # absent hit means "filtered", not "not indexed yet".
    stack.wait_for_search("bob", marker, zurich.doc_id)
    stack.wait_for_search("alice", marker, geneva.doc_id)

    assert stack.search_ids("alice", marker) == {geneva.doc_id}
    assert stack.search_ids("bob", marker) == {zurich.doc_id}

    alice_zurich = stack.request("GET", f"/documents/{zurich.doc_id}", user="alice")
    bob_geneva = stack.request("GET", f"/documents/{geneva.doc_id}", user="bob")

    assert alice_zurich.status_code == 404
    assert alice_zurich.json()["errorCode"] == "NOT_FOUND"
    assert bob_geneva.status_code == 404
    assert bob_geneva.json()["errorCode"] == "NOT_FOUND"


def test_upload_requires_the_records_admin_role(stack: Stack) -> None:
    response = stack.request(
        "POST",
        "/documents",
        user="alice",
        json=_create_body(filename=f"zz-role-{uuid4().hex[:12]}.pdf"),
    )

    assert response.status_code == 403
    assert response.json()["errorCode"] == "FORBIDDEN"


def test_upload_rejects_a_non_pdf_or_an_oversized_object(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    non_pdf = stack.request(
        "POST",
        "/documents",
        user="rita",
        json=_create_body(filename=f"zz-mime-{marker}.pdf", mime="text/plain"),
    )
    oversized = stack.request(
        "POST",
        "/documents",
        user="rita",
        json=_create_body(filename=f"zz-size-{marker}.pdf", size_bytes=52_428_801),
    )

    assert non_pdf.status_code == 400
    assert non_pdf.json()["errorCode"] == "VALIDATION_FAILED"
    assert oversized.status_code == 400
    assert oversized.json()["errorCode"] == "VALIDATION_FAILED"


def test_presigned_upload_moves_uploading_to_registered(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    filename = f"zz-register-{marker}.pdf"
    created = stack.request(
        "POST",
        "/documents",
        user="rita",
        json=_create_body(filename=filename),
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    doc_id = payload["docId"]

    try:
        assert set(payload) == {"docId", "version", "uploadUrl"}
        assert payload["version"] == 1

        presigned = httpx.URL(payload["uploadUrl"])
        assert presigned.params.get("X-Amz-Expires") == "900"
        signed_headers = presigned.params.get("X-Amz-SignedHeaders", "")
        assert "content-type" in signed_headers
        assert "x-amz-meta-sha256" in signed_headers

        before_upload = stack.request("GET", f"/documents/{doc_id}", user="rita")
        assert before_upload.status_code == 200
        assert before_upload.json()["status"] == "UPLOADING"

        _upload(payload["uploadUrl"])
        registered = stack.wait_for_document_in(doc_id, "rita", POST_REGISTRATION)

        assert registered["tenant"] == "acme"
        assert registered["aclGroups"] == [GENEVA]
        assert registered["filename"] == filename
    finally:
        stack.request(
            "DELETE",
            f"/documents/{doc_id}",
            user="rita",
            json={"reasonCode": "TEST_CLEANUP"},
        )


def test_upload_list_search_rename_archive_flow(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    renamed_marker = uuid4().hex[:12]
    # Keep the marker a standalone token: a bare ``<hex>.pdf`` can be tokenised
    # as a number-like token when the hex starts with a digit.
    original = f"zz-flow-{marker}-report.pdf"
    renamed = f"zz-renamed-{renamed_marker}-report.pdf"

    created = stack.request(
        "POST",
        "/documents",
        user="rita",
        json=_create_body(filename=original, doc_class="general"),
    )
    assert created.status_code == 201, created.text
    doc_id = created.json()["docId"]

    try:
        _upload(created.json()["uploadUrl"])
        stack.wait_for_document_in(doc_id, "rita", POST_REGISTRATION)

        listed = stack.request("GET", "/documents", user="rita", params={"q": marker})
        assert listed.status_code == 200
        assert doc_id in {item["docId"] for item in listed.json()["items"]}
        stack.wait_for_search("rita", marker, doc_id)
        stack.wait_for_document_in(doc_id, "rita", frozenset({"PROCESSED", "INDEXED"}))

        patched = stack.request(
            "PATCH",
            f"/documents/{doc_id}",
            user="rita",
            json={
                "filename": renamed,
                "docClass": "client",
                "aclGroups": [GENEVA],
            },
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["filename"] == renamed
        assert patched.json()["docClass"] == "client"
        assert patched.json()["aclGroups"] == [GENEVA]

        detail = stack.request("GET", f"/documents/{doc_id}", user="rita")
        assert detail.status_code == 200
        assert detail.json()["filename"] == renamed

        stack.wait_for_search("rita", renamed_marker, doc_id)

        archived = stack.request(
            "DELETE",
            f"/documents/{doc_id}",
            user="rita",
            json={"reasonCode": "SUPERSEDED"},
        )
        assert archived.status_code == 200, archived.text
        assert archived.json()["archived"] is True

        after = stack.request("GET", f"/documents/{doc_id}", user="rita")
        assert after.status_code == 200
        assert after.json()["archived"] is True

        stack.wait_for_search("rita", renamed_marker, doc_id, present=False)
        listed_ids = {
            item["docId"]
            for item in stack.request("GET", "/documents", user="rita").json()["items"]
        }
        assert doc_id not in listed_ids

        assert stack.audit_exists(f"audit/acme/upload/{doc_id}.json")
        assert stack.audit_exists(f"audit/acme/archive/{doc_id}.json")
    finally:
        stack.request(
            "DELETE",
            f"/documents/{doc_id}",
            user="rita",
            json={"reasonCode": "TEST_CLEANUP"},
        )
