"""BFF routes: route shape, status mapping, directory entitlements, auth failures."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from fakes import (
    NOW,
    SHA,
    FakeDirectory,
    FakeDocuments,
    FakeFileIndex,
    FakeRaw,
    FixedDateTime,
    RecordingUnitOfWork,
    make_record,
)

from rag.commons.errors import ErrorCode, TransientError
from rag.file_service.business.archive import ArchiveService
from rag.file_service.business.dispatch import RequestDispatcher
from rag.file_service.business.documents import DocumentService
from rag.file_service.business.entitlement import EntitlementResolver
from rag.file_service.business.upload import UploadService
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.directory import DirectoryUser
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.routes.documents import handle_http

GENEVA_ADMIN = DirectoryUser(
    user_id="u-rita",
    groups=("/acme/geneva",),
    roles=("user", "records-admin"),
)
GENEVA_USER = DirectoryUser(user_id="u-alice", groups=("/acme/geneva",), roles=("user",))
ZURICH_USER = DirectoryUser(user_id="u-bob", groups=("/acme/zurich",), roles=("user",))
NO_GROUP = DirectoryUser(user_id="u-bot", groups=(), roles=("ci-runner",))


def _build(
    records=None,
    *,
    users=None,
    index=None,
    raw=None,
    directory_error=None,
):
    documents = FakeDocuments(records or [])
    raw = raw or FakeRaw()
    file_index = index or FakeFileIndex()
    directory = FakeDirectory(
        users
        if users is not None
        else {
            "u-rita": GENEVA_ADMIN,
            "u-alice": GENEVA_USER,
            "u-bob": ZURICH_USER,
            "u-bot": NO_GROUP,
        },
        error=directory_error,
    )
    dispatcher = RequestDispatcher(
        uploads=UploadService(
            documents,
            raw,
            file_index=file_index,
            upload_ttl_seconds=900,
            max_upload_bytes=52_428_800,
            clock=FixedDateTime(NOW),
            id_factory=lambda: "doc-new",
        ),
        documents=DocumentService(
            documents,
            file_index,
            clock=FixedDateTime(NOW),
        ),
        archive=ArchiveService(
            documents,
            file_index=file_index,
            clock=FixedDateTime(NOW),
        ),
        entitlements=EntitlementResolver(
            directory,
            cache=EntitlementCache(ttl_seconds=60),
        ),
        unit_of_work_factory=RecordingUnitOfWork,
    )
    return dispatcher, documents, directory


def _event(  # noqa: PLR0913 - a test helper mirroring the proxy event shape
    method: str,
    resource: str,
    *,
    path: str | None = None,
    doc_id: str | None = None,
    query: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    user_id: str | None = "u-rita",
    groups: str = '["/acme/zurich"]',
    roles: str = '["user"]',
    base64_encoded: bool = False,
) -> dict[str, Any]:
    request_context: dict[str, Any] = {"requestId": "req-1"}
    if user_id is not None:
        request_context["authorizer"] = {
            "userId": user_id,
            "tenant": "acme",
            "groups": groups,
            "roles": roles,
            "scope": "openid",
            "azp": "rag-web",
        }
    encoded_body: str | None = None
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        encoded_body = (
            base64.b64encode(raw_body).decode("ascii")
            if base64_encoded
            else raw_body.decode("utf-8")
        )
    return {
        "httpMethod": method,
        "resource": resource,
        "path": path or (resource.replace("{docId}", doc_id or "")),
        "pathParameters": {"docId": doc_id} if doc_id else None,
        "queryStringParameters": query,
        "requestContext": request_context,
        "body": encoded_body,
        "isBase64Encoded": base64_encoded,
    }


def _call(event: dict[str, Any], dispatcher: RequestDispatcher) -> tuple[int, dict[str, Any]]:
    response = asyncio.run(handle_http(event, dispatcher))
    return response["statusCode"], json.loads(response["body"])


def _create_body(**overrides: Any) -> dict[str, Any]:
    values = {
        "filename": "policy-2026-01.pdf",
        "sizeBytes": 100,
        "sha256": SHA,
        "mime": "application/pdf",
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
    }
    values.update(overrides)
    return values


def test_health_needs_no_authorization() -> None:
    dispatcher, _, directory = _build()

    status, body = _call(_event("GET", "/health", user_id=None), dispatcher)

    assert status == 200
    assert body == {"status": "ok"}
    assert directory.calls == 0


def test_missing_authorizer_context_is_401() -> None:
    dispatcher, _, _ = _build()

    status, body = _call(_event("GET", "/documents", user_id=None), dispatcher)

    assert status == 401
    assert body["errorCode"] == "INVALID_TOKEN"


def test_unknown_route_is_404() -> None:
    dispatcher, _, _ = _build()

    status, body = _call(_event("GET", "/secrets"), dispatcher)

    assert status == 404
    assert body["errorCode"] == "NOT_FOUND"


def test_post_creates_an_uploading_record() -> None:
    dispatcher, documents, _ = _build()

    status, body = _call(
        _event("POST", "/documents", body=_create_body()),
        dispatcher,
    )

    assert status == 201
    assert body["docId"] == "doc-new"
    assert body["uploadUrl"].startswith("https://s3.test/")
    assert documents.records["doc-new"].status.value == "UPLOADING"


def test_post_uses_directory_groups_not_the_authorizer_claims() -> None:
    dispatcher, _, _ = _build()

    status, body = _call(
        _event(
            "POST",
            "/documents",
            body=_create_body(aclGroups=["/acme/zurich"]),
            groups='["/acme/zurich"]',
            roles='["user", "records-admin"]',
        ),
        dispatcher,
    )

    assert status == 403
    assert body["errorCode"] == "FORBIDDEN"


def test_post_accepts_a_base64_encoded_body() -> None:
    dispatcher, _, _ = _build()

    status, _ = _call(
        _event("POST", "/documents", body=_create_body(), base64_encoded=True),
        dispatcher,
    )

    assert status == 201


def test_post_rejects_an_invalid_body_without_echoing_it() -> None:
    dispatcher, _, _ = _build()

    status, body = _call(_event("POST", "/documents", body={"filename": "x"}), dispatcher)

    assert status == 400
    assert body == {"errorCode": "VALIDATION_FAILED"}


def test_list_returns_only_directory_entitled_files() -> None:
    records = [
        make_record(doc_id="geneva", acl_groups=("/acme/geneva",)),
        make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
    ]
    dispatcher, _, _ = _build(records)

    status, body = _call(_event("GET", "/documents", user_id="u-alice"), dispatcher)

    assert status == 200
    assert [item["docId"] for item in body["items"]] == ["geneva"]


class FailingIndex(FileIndexRepository):
    def __init__(self) -> None:
        pass

    async def search(self, **kwargs):
        raise TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "open search down")


def test_name_search_uses_the_index_and_refilters_results() -> None:
    records = [
        make_record(doc_id="geneva", acl_groups=("/acme/geneva",)),
        make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
    ]
    index = FakeFileIndex(("geneva", "zurich"))
    dispatcher, _, _ = _build(records, index=index)

    status, body = _call(
        _event("GET", "/documents", query={"q": "policy"}, user_id="u-alice"),
        dispatcher,
    )

    assert status == 200
    assert [item["docId"] for item in body["items"]] == ["geneva"]
    assert index.calls[0]["filename_query"] == "policy"
    assert index.calls[0]["tenant"] == "acme"


def test_name_search_failure_fails_closed() -> None:
    dispatcher, _, _ = _build([make_record()], index=FailingIndex())

    status, body = _call(
        _event("GET", "/documents", query={"q": "policy"}, user_id="u-alice"),
        dispatcher,
    )

    assert status == 503
    assert body["errorCode"] == "DEPENDENCY_UNAVAILABLE"


def test_get_of_another_tenants_document_is_404() -> None:
    records = [make_record(doc_id="zurich", acl_groups=("/acme/zurich",))]
    dispatcher, _, _ = _build(records)

    status, body = _call(
        _event("GET", "/documents/{docId}", doc_id="zurich", user_id="u-alice"),
        dispatcher,
    )

    assert status == 404
    assert body["errorCode"] == "NOT_FOUND"


def test_patch_requires_records_admin() -> None:
    dispatcher, _, _ = _build([make_record()])

    status, body = _call(
        _event(
            "PATCH",
            "/documents/{docId}",
            doc_id="doc-1",
            user_id="u-alice",
            body={"filename": "new.pdf"},
        ),
        dispatcher,
    )

    assert status == 403
    assert body["errorCode"] == "FORBIDDEN"


def test_patch_renames_for_a_records_admin() -> None:
    dispatcher, documents, _ = _build([make_record()])

    status, body = _call(
        _event(
            "PATCH",
            "/documents/{docId}",
            doc_id="doc-1",
            body={"filename": "renamed.pdf", "docClass": "client"},
        ),
        dispatcher,
    )

    assert status == 200
    assert body["filename"] == "renamed.pdf"
    assert body["docClass"] == "client"
    assert documents.records["doc-1"].filename == "renamed.pdf"


def test_delete_archives_and_a_later_get_still_finds_it() -> None:
    dispatcher, documents, _ = _build([make_record()])

    status, body = _call(
        _event("DELETE", "/documents/{docId}", doc_id="doc-1", body={"reasonCode": "SUPERSEDED"}),
        dispatcher,
    )
    assert status == 200
    assert body["archived"] is True
    assert documents.records["doc-1"].archived is True

    status, body = _call(
        _event("GET", "/documents/{docId}", doc_id="doc-1"),
        dispatcher,
    )
    assert status == 200
    assert body["archived"] is True


def test_route_can_be_derived_from_the_path() -> None:
    dispatcher, _, _ = _build([make_record()])
    event = _event("GET", "/documents/{docId}", doc_id="doc-1")
    event["resource"] = None
    event["path"] = "/documents/doc-1"
    event["pathParameters"] = None

    status, body = _call(event, dispatcher)

    assert status == 200
    assert body["docId"] == "doc-1"


def test_invalid_status_query_is_400() -> None:
    dispatcher, _, _ = _build()

    status, body = _call(
        _event("GET", "/documents", query={"status": "NOT_A_STATUS"}),
        dispatcher,
    )

    assert status == 400
    assert body["errorCode"] == "VALIDATION_FAILED"


def test_directory_failure_fails_closed_with_403() -> None:
    dispatcher, _, _ = _build(
        directory_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down")
    )

    status, body = _call(_event("GET", "/documents"), dispatcher)

    assert status == 403
    assert body["errorCode"] == "ENTITLEMENT_MISSING"


def test_empty_directory_groups_fail_closed() -> None:
    dispatcher, _, _ = _build()

    status, body = _call(_event("GET", "/documents", user_id="u-bot"), dispatcher)

    assert status == 403
    assert body["errorCode"] == "ENTITLEMENT_MISSING"
