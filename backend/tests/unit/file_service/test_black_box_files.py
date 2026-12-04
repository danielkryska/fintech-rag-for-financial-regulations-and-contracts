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
    FakeProcessing,
    FakeRaw,
    FixedDateTime,
    RecordingUnitOfWork,
    make_record,
)

from rag.commons.errors import ErrorCode
from rag.file_service.business.archive import ArchiveService
from rag.file_service.business.dispatch import RequestDispatcher
from rag.file_service.business.documents import DocumentService
from rag.file_service.business.entitlement import EntitlementResolver
from rag.file_service.business.retry import RetryService
from rag.file_service.business.upload import UploadService
from rag.file_service.cache import EntitlementCache
from rag.file_service.repositories.directory import DirectoryUser
from rag.file_service.routes.documents import handle_http

ADMIN = DirectoryUser(
    user_id="u-rita",
    groups=("/acme/geneva",),
    roles=("user", "records-admin"),
)
READER = DirectoryUser(user_id="u-alice", groups=("/acme/geneva",), roles=("user",))
OTHER_TENANT = DirectoryUser(
    user_id="u-cara",
    groups=("/other/zurich",),
    roles=("user", "records-admin"),
)
USERS = {
    "u-rita": ADMIN,
    "u-alice": READER,
    "u-cara": OTHER_TENANT,
}


async def _service_token() -> str:
    return "rag-ingest-token"


class TrackingFactory:
    def __init__(self) -> None:
        self.units: list[RecordingUnitOfWork] = []

    def __call__(self) -> RecordingUnitOfWork:
        unit = RecordingUnitOfWork()
        self.units.append(unit)
        return unit


class BlackBox:
    def __init__(
        self,
        records: list[Any] | None = None,
        *,
        index: FakeFileIndex | None = None,
    ) -> None:
        self.documents = FakeDocuments(records or [])
        self.processing = FakeProcessing()
        self.raw = FakeRaw()
        self.index = index or FakeFileIndex()
        self.directory = FakeDirectory(USERS)
        self.factory = TrackingFactory()
        self.dispatcher = RequestDispatcher(
            uploads=UploadService(
                self.documents,
                self.raw,
                file_index=self.index,
                upload_ttl_seconds=900,
                max_upload_bytes=52_428_800,
                clock=FixedDateTime(NOW),
                id_factory=lambda: "doc-new",
            ),
            documents=DocumentService(
                self.documents,
                self.index,
                clock=FixedDateTime(NOW),
            ),
            archive=ArchiveService(
                self.documents,
                file_index=self.index,
                clock=FixedDateTime(NOW),
            ),
            retries=RetryService(
                self.documents,
                self.processing,
                service_token=_service_token,
                clock=FixedDateTime(NOW),
            ),
            entitlements=EntitlementResolver(
                self.directory,
                cache=EntitlementCache(ttl_seconds=60),
            ),
            unit_of_work_factory=self.factory,
        )

    def call(self, event: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        response = asyncio.run(handle_http(event, self.dispatcher))
        return response["statusCode"], json.loads(response["body"])


def _event(  # noqa: PLR0913 - a test helper mirroring the proxy event shape
    method: str,
    resource: str,
    *,
    doc_id: str | None = None,
    query: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    user_id: str = "u-rita",
) -> dict[str, Any]:
    return {
        "httpMethod": method,
        "resource": resource,
        "path": resource.replace("{docId}", doc_id or ""),
        "pathParameters": {"docId": doc_id} if doc_id else None,
        "queryStringParameters": query,
        "requestContext": {
            "requestId": "req-black-box",
            "authorizer": {"userId": user_id, "tenant": "acme"},
        },
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }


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


def test_presigned_upload_happy_path() -> None:
    app = BlackBox()

    status, body = app.call(_event("POST", "/documents", body=_create_body()))

    assert status == 201
    assert body["docId"] == "doc-new"
    assert body["version"] == 1
    assert body["uploadUrl"].startswith("https://s3.test/raw/acme/doc-new/1/")
    record = app.documents.records["doc-new"]
    assert record.tenant == "acme"
    assert record.status.value == "UPLOADING"
    assert app.raw.presign_calls == [
        {
            "object_key": "raw/acme/doc-new/1/policy-2026-01.pdf",
            "sha256": SHA,
            "content_length": 100,
            "ttl_seconds": 900,
        }
    ]
    assert app.factory.units[0].audit_entries[0].stage == "upload"


def test_upload_regression_requires_records_admin() -> None:
    app = BlackBox()

    status, body = app.call(_event("POST", "/documents", body=_create_body(), user_id="u-alice"))

    assert status == 403
    assert body == {"errorCode": ErrorCode.FORBIDDEN}
    assert app.documents.records == {}
    assert app.raw.presign_calls == []


def test_list_is_filtered_by_tenant_and_acl() -> None:
    app = BlackBox(
        [
            make_record(doc_id="geneva", acl_groups=("/acme/geneva",)),
            make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
            make_record(doc_id="other", tenant="other", acl_groups=("/other/zurich",)),
        ]
    )

    status, body = app.call(_event("GET", "/documents", user_id="u-alice"))

    assert status == 200
    assert body["total"] == 1
    assert [item["docId"] for item in body["items"]] == ["geneva"]


def test_search_regression_refilters_index_candidates_by_tenant_and_acl() -> None:
    index = FakeFileIndex(("geneva", "zurich", "other"))
    app = BlackBox(
        [
            make_record(doc_id="geneva", acl_groups=("/acme/geneva",)),
            make_record(doc_id="zurich", acl_groups=("/acme/zurich",)),
            make_record(doc_id="other", tenant="other", acl_groups=("/other/zurich",)),
        ],
        index=index,
    )

    status, body = app.call(_event("GET", "/documents", query={"q": "policy"}, user_id="u-alice"))

    assert status == 200
    assert [item["docId"] for item in body["items"]] == ["geneva"]
    assert index.calls[0]["filename_query"] == "policy"
    assert index.calls[0]["tenant"] == "acme"
    assert index.calls[0]["acl_groups"] == frozenset({"/acme/geneva"})


def test_archive_happy_path_keeps_the_document_readable() -> None:
    app = BlackBox([make_record()])

    status, body = app.call(
        _event(
            "DELETE",
            "/documents/{docId}",
            doc_id="doc-1",
            body={"reasonCode": "SUPERSEDED"},
        )
    )
    assert status == 200
    assert body["archived"] is True
    assert app.documents.records["doc-1"].archived is True
    assert app.factory.units[0].audit_entries[0].stage == "archive"

    status, body = app.call(_event("GET", "/documents/{docId}", doc_id="doc-1"))

    assert status == 200
    assert body["docId"] == "doc-1"
    assert body["archived"] is True


def test_archive_regression_requires_records_admin() -> None:
    app = BlackBox([make_record()])

    status, body = app.call(
        _event("DELETE", "/documents/{docId}", doc_id="doc-1", user_id="u-alice")
    )

    assert status == 403
    assert body == {"errorCode": ErrorCode.FORBIDDEN}
    assert app.documents.archived == []
    assert app.documents.records["doc-1"].archived is False
