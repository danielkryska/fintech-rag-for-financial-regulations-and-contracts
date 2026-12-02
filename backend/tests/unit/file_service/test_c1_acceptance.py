"""C1 acceptance at the route boundary: ACL isolation, CRUD, audit, revocation.

These tests exercise the representation -> dispatcher -> business -> repository
path with in-memory fakes. They close the step-11 scenarios that need more than
one layer: the directory stays authoritative, archive is a flag plus an audit
entry, and a revoked entitlement fails closed once the 60 s cache lapses.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fakes import (
    NOW,
    SHA,
    FakeDirectory,
    FakeDocuments,
    FakeFileIndex,
    FakeMonotonic,
    FakeRaw,
    FixedDateTime,
    RecordingUnitOfWork,
    make_record,
)

from rag.file_service.business.archive import ArchiveService
from rag.file_service.business.dispatch import RequestDispatcher
from rag.file_service.business.documents import DocumentService
from rag.file_service.business.entitlement import EntitlementResolver
from rag.file_service.business.upload import UploadService
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.directory import DirectoryUser
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.routes.documents import handle_http

GENEVA_ADMIN = DirectoryUser(
    user_id="u-rita",
    groups=("/acme/geneva",),
    roles=("user", "records-admin"),
)
GENEVA_USER = DirectoryUser(user_id="u-alice", groups=("/acme/geneva",), roles=("user",))
ZURICH_USER = DirectoryUser(user_id="u-bob", groups=("/acme/zurich",), roles=("user",))


class TrackingFactory:
    """Capture the unit of work the dispatcher opens for each request."""

    def __init__(self) -> None:
        self.units: list[RecordingUnitOfWork] = []

    def __call__(self) -> RecordingUnitOfWork:
        unit = RecordingUnitOfWork()
        self.units.append(unit)
        return unit


def _build(records: list[Any] | None = None, *, clock: FakeMonotonic | None = None):
    documents = FakeDocuments(records or [])
    file_index = FakeFileIndex()
    directory = FakeDirectory(
        {
            "u-rita": GENEVA_ADMIN,
            "u-alice": GENEVA_USER,
            "u-bob": ZURICH_USER,
        }
    )
    factory = TrackingFactory()
    cache = (
        EntitlementCache(ttl_seconds=60, clock=clock)
        if clock is not None
        else EntitlementCache(ttl_seconds=60)
    )
    dispatcher = RequestDispatcher(
        uploads=UploadService(
            documents,
            FakeRaw(),
            file_index=file_index,
            upload_ttl_seconds=900,
            max_upload_bytes=52_428_800,
            clock=FixedDateTime(NOW),
            id_factory=lambda: "doc-new",
        ),
        documents=DocumentService(documents, file_index, clock=FixedDateTime(NOW)),
        archive=ArchiveService(documents, file_index=file_index, clock=FixedDateTime(NOW)),
        entitlements=EntitlementResolver(directory, cache=cache),
        unit_of_work_factory=factory,
    )
    return dispatcher, documents, directory, factory


def _event(  # noqa: PLR0913 - a test helper mirroring the proxy event shape
    method: str,
    resource: str,
    *,
    doc_id: str | None = None,
    query: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    user_id: str = "u-rita",
    groups: str = '["/acme/geneva"]',
    roles: str = '["user","records-admin"]',
) -> dict[str, Any]:
    return {
        "httpMethod": method,
        "resource": resource,
        "path": resource.replace("{docId}", doc_id or ""),
        "pathParameters": {"docId": doc_id} if doc_id else None,
        "queryStringParameters": query,
        "requestContext": {
            "requestId": "req-c1",
            "authorizer": {
                "userId": user_id,
                "tenant": "acme",
                "groups": groups,
                "roles": roles,
            },
        },
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }


def _call(event: dict[str, Any], dispatcher: RequestDispatcher) -> tuple[int, dict[str, Any]]:
    response = asyncio.run(handle_http(event, dispatcher))
    return response["statusCode"], json.loads(response["body"])


def _create_body(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "filename": "policy-2026-01.pdf",
        "sizeBytes": 100,
        "sha256": SHA,
        "mime": "application/pdf",
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
    }
    values.update(overrides)
    return values


def test_alice_cannot_see_bobs_zurich_file_and_bob_cannot_see_geneva() -> None:
    records = [
        make_record(doc_id="geneva", acl_groups=("/acme/geneva",)),
        make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
    ]
    dispatcher, _, _, _ = _build(records)

    alice_status, alice_body = _call(
        _event("GET", "/documents", user_id="u-alice", groups='["/acme/geneva"]'),
        dispatcher,
    )
    bob_status, bob_body = _call(
        _event(
            "GET",
            "/documents",
            user_id="u-bob",
            groups='["/acme/zurich"]',
            roles='["user"]',
        ),
        dispatcher,
    )

    assert alice_status == 200
    assert [item["docId"] for item in alice_body["items"]] == ["geneva"]
    assert bob_status == 200
    assert [item["docId"] for item in bob_body["items"]] == ["zurich"]

    alice_denied, _ = _call(
        _event(
            "GET",
            "/documents/{docId}",
            doc_id="zurich",
            user_id="u-alice",
            groups='["/acme/geneva"]',
        ),
        dispatcher,
    )
    bob_denied, _ = _call(
        _event(
            "GET",
            "/documents/{docId}",
            doc_id="geneva",
            user_id="u-bob",
            groups='["/acme/zurich"]',
            roles='["user"]',
        ),
        dispatcher,
    )

    assert alice_denied == 404
    assert bob_denied == 404


def test_reads_use_directory_groups_not_the_authorizer_claims() -> None:
    records = [make_record(doc_id="zurich", acl_groups=("/acme/zurich",))]
    dispatcher, _, _, _ = _build(records)

    # Alice's signed claims say Zurich and records-admin, but her directory
    # record says Geneva and user. Only the directory may decide.
    status, body = _call(
        _event(
            "GET",
            "/documents",
            user_id="u-alice",
            groups='["/acme/zurich"]',
            roles='["user","records-admin"]',
        ),
        dispatcher,
    )

    assert status == 200
    assert body == {"items": [], "total": 0}


def test_get_returns_detail_for_an_entitled_caller() -> None:
    dispatcher, _, _, _ = _build([make_record()])

    status, body = _call(
        _event("GET", "/documents/{docId}", doc_id="doc-1", user_id="u-alice"),
        dispatcher,
    )

    assert status == 200
    assert body["docId"] == "doc-1"
    assert body["tenant"] == "acme"
    assert body["aclGroups"] == ["/acme/geneva"]
    assert body["archived"] is False


def test_patch_updates_rename_doc_class_and_acl_metadata() -> None:
    dispatcher, documents, _, factory = _build([make_record()])

    status, body = _call(
        _event(
            "PATCH",
            "/documents/{docId}",
            doc_id="doc-1",
            body={
                "filename": "../renamed.pdf",
                "docClass": "client",
                "aclGroups": ["/acme/geneva"],
            },
        ),
        dispatcher,
    )

    assert status == 200
    assert body["filename"] == "renamed.pdf"
    assert body["docClass"] == "client"
    assert body["aclGroups"] == ["/acme/geneva"]
    assert documents.update_calls[0].filename == "renamed.pdf"
    assert factory.units[0].audit_entries[0].stage == "document"


def test_patch_cannot_widen_the_acl_beyond_the_directory_groups() -> None:
    dispatcher, documents, _, _ = _build([make_record()])

    status, body = _call(
        _event(
            "PATCH",
            "/documents/{docId}",
            doc_id="doc-1",
            body={"aclGroups": ["/acme/zurich"]},
        ),
        dispatcher,
    )

    assert status == 403
    assert body["errorCode"] == "FORBIDDEN"
    assert documents.update_calls == []


def test_delete_archives_and_audits_without_a_hard_delete() -> None:
    dispatcher, documents, _, factory = _build([make_record()])

    status, body = _call(
        _event(
            "DELETE",
            "/documents/{docId}",
            doc_id="doc-1",
            body={"reasonCode": "SUPERSEDED"},
        ),
        dispatcher,
    )

    assert status == 200
    assert body["archived"] is True
    assert documents.archived == ["doc-1"]
    assert documents.records["doc-1"].archived is True
    entry = factory.units[0].audit_entries[0]
    assert entry.stage == "archive"
    assert entry.reason_code == "SUPERSEDED"
    assert entry.counts == {"archived": 1}
    assert not hasattr(DocumentsRepository, "delete")

    status, body = _call(
        _event("GET", "/documents/{docId}", doc_id="doc-1"),
        dispatcher,
    )
    assert status == 200
    assert body["archived"] is True


def test_entitlement_revocation_takes_effect_within_60_seconds() -> None:
    clock = FakeMonotonic()
    dispatcher, _, directory, _ = _build([make_record()], clock=clock)

    first, _ = _call(
        _event("GET", "/documents", user_id="u-alice", groups='["/acme/geneva"]'),
        dispatcher,
    )
    assert first == 200

    directory.users["u-alice"] = DirectoryUser(
        user_id="u-alice",
        groups=(),
        roles=("user",),
    )

    clock.advance(59.9)
    cached, _ = _call(
        _event("GET", "/documents", user_id="u-alice", groups='["/acme/geneva"]'),
        dispatcher,
    )
    assert cached == 200
    assert directory.calls == 1

    clock.advance(0.2)
    revoked, body = _call(
        _event("GET", "/documents", user_id="u-alice", groups='["/acme/geneva"]'),
        dispatcher,
    )
    assert revoked == 403
    assert body["errorCode"] == "ENTITLEMENT_MISSING"
    assert directory.calls == 2


def test_post_response_matches_the_create_contract_and_starts_uploading() -> None:
    dispatcher, documents, _, _ = _build()

    status, body = _call(_event("POST", "/documents", body=_create_body()), dispatcher)

    assert status == 201
    assert set(body) == {"docId", "version", "uploadUrl"}
    assert documents.records["doc-new"].status.value == "UPLOADING"


def test_post_rejects_a_non_pdf_mime() -> None:
    dispatcher, _, _, _ = _build()

    status, body = _call(
        _event("POST", "/documents", body=_create_body(mime="text/plain")),
        dispatcher,
    )

    assert status == 400
    assert body["errorCode"] == "VALIDATION_FAILED"


def test_post_rejects_an_object_over_50_mb() -> None:
    dispatcher, _, _, _ = _build()

    status, body = _call(
        _event("POST", "/documents", body=_create_body(sizeBytes=52_428_801)),
        dispatcher,
    )

    assert status == 400
    assert body["errorCode"] == "VALIDATION_FAILED"
