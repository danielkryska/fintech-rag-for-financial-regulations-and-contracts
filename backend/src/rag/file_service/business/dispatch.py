from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from rag.commons.auth import Entitlements
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.uow import UnitOfWork
from rag.contracts.dtos import (
    DocumentArchiveRequest,
    DocumentCreateRequest,
    DocumentSearchQuery,
    DocumentUpdateRequest,
    RetryRequest,
)
from rag.file_service.business.archive import ArchiveService
from rag.file_service.business.documents import DocumentService
from rag.file_service.business.entitlement import EntitlementResolver, require_entitled_groups
from rag.file_service.business.retry import RetryService
from rag.file_service.business.upload import UploadService
from rag.file_service.events import HEALTH_RESOURCE

UnitOfWorkFactory = Callable[[], UnitOfWork]

Route = tuple[str, str]
DOCUMENTS_ROUTE: Route = ("GET", "/documents")
DOCUMENT_ITEM_ROUTE: Route = ("GET", "/documents/{docId}")
RETRY_ROUTE: Route = ("POST", "/documents/{docId}/retry")
HEALTH_ROUTE: Route = ("GET", HEALTH_RESOURCE)
ROUTES: frozenset[Route] = frozenset(
    {
        ("POST", "/documents"),
        DOCUMENTS_ROUTE,
        DOCUMENT_ITEM_ROUTE,
        ("PATCH", "/documents/{docId}"),
        ("DELETE", "/documents/{docId}"),
        RETRY_ROUTE,
        HEALTH_ROUTE,
    }
)

_HTTP_OK = 200
_HTTP_CREATED = 201


@dataclass(frozen=True, slots=True)
class HandlerResult:
    status_code: int
    body: dict[str, Any]


class RequestDispatcher:
    def __init__(  # noqa: PLR0913 - one dispatcher's explicit dependencies
        self,
        *,
        uploads: UploadService,
        documents: DocumentService,
        archive: ArchiveService,
        retries: RetryService,
        entitlements: EntitlementResolver,
        unit_of_work_factory: UnitOfWorkFactory,
    ) -> None:
        self._uploads = uploads
        self._documents = documents
        self._archive = archive
        self._retries = retries
        self._entitlements = entitlements
        self._unit_of_work_factory = unit_of_work_factory

    async def handle(  # noqa: PLR0913 - one request's transport fields
        self,
        *,
        method: str,
        resource: str,
        doc_id: str | None,
        query: Mapping[str, str],
        user_id: str | None,
        body: str | None,
    ) -> HandlerResult:
        route = (method.upper(), _normalise_resource(resource))
        if route == HEALTH_ROUTE:
            return HandlerResult(_HTTP_OK, {"status": "ok"})
        if route not in ROUTES:
            raise PermanentError(ErrorCode.NOT_FOUND, "the route was not found")
        if not user_id:
            raise PermanentError(ErrorCode.INVALID_TOKEN, "the request is not authenticated")

        entitlements = await self._entitlements.resolve(user_id)
        require_entitled_groups(entitlements)
        unit_of_work = self._unit_of_work_factory()
        try:
            result = await self._dispatch_route(
                route,
                doc_id=doc_id,
                query=query,
                body=body,
                entitlements=entitlements,
                unit_of_work=unit_of_work,
            )
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise
        return result

    async def _dispatch_route(  # noqa: PLR0913 - one request's parsed fields
        self,
        route: Route,
        *,
        doc_id: str | None,
        query: Mapping[str, str],
        body: str | None,
        entitlements: Entitlements,
        unit_of_work: UnitOfWork,
    ) -> HandlerResult:
        if route == ("POST", "/documents"):
            create = _parse_body(DocumentCreateRequest, body)
            response = await self._uploads.create(create, entitlements, unit_of_work)
            return HandlerResult(_HTTP_CREATED, response.model_dump(mode="json"))
        if route == DOCUMENTS_ROUTE:
            search = _parse_query(query)
            listing = await self._documents.list_visible(search, entitlements)
            return HandlerResult(_HTTP_OK, listing.model_dump(mode="json"))
        if route == DOCUMENT_ITEM_ROUTE:
            document = await self._documents.get(_require_doc_id(doc_id), entitlements)
            return HandlerResult(_HTTP_OK, document.model_dump(mode="json"))
        if route == ("PATCH", "/documents/{docId}"):
            update = _parse_body(DocumentUpdateRequest, body)
            updated = await self._documents.update(
                _require_doc_id(doc_id),
                update,
                entitlements,
                unit_of_work,
            )
            return HandlerResult(_HTTP_OK, updated.model_dump(mode="json"))
        if route == RETRY_ROUTE:
            _parse_retry_body(body)
            retried = await self._retries.retry(
                _require_doc_id(doc_id),
                entitlements,
                unit_of_work,
            )
            return HandlerResult(_HTTP_OK, retried.model_dump(mode="json"))
        archive_request = _parse_archive_body(body)
        archived = await self._archive.archive(
            _require_doc_id(doc_id),
            archive_request,
            entitlements,
            unit_of_work,
        )
        return HandlerResult(_HTTP_OK, archived.model_dump(mode="json"))


def _parse_body[ModelT: BaseModel](model: type[ModelT], body: str | None) -> ModelT:
    if body is None or not body.strip():
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the request body is required")
    try:
        return model.model_validate_json(body)
    except ValidationError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the request body is invalid",
            cause=exc,
        ) from exc


def _parse_archive_body(body: str | None) -> DocumentArchiveRequest:
    if body is None or not body.strip():
        return DocumentArchiveRequest()
    return _parse_body(DocumentArchiveRequest, body)


def _parse_retry_body(body: str | None) -> RetryRequest:
    if body is None or not body.strip():
        return RetryRequest()
    return _parse_body(RetryRequest, body)


def _parse_query(query: Mapping[str, str]) -> DocumentSearchQuery:
    # Omit absent parameters rather than passing an explicit null: the contract
    # allows absence and rejects an explicit null for these non-null fields.
    raw: dict[str, str] = {}
    filename_query = query.get("q")
    if filename_query:
        raw["q"] = filename_query
    status = query.get("status")
    if status:
        raw["status"] = status
    try:
        return DocumentSearchQuery.model_validate(raw)
    except ValidationError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the query parameters are invalid",
            cause=exc,
        ) from exc


def _require_doc_id(doc_id: str | None) -> str:
    if not doc_id:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the document id is missing")
    return doc_id


def _normalise_resource(resource: str) -> str:
    value = resource.strip()
    if not value:
        return "/"
    if not value.startswith("/"):
        value = f"/{value}"
    if len(value) > 1:
        value = value.rstrip("/")
    return value


__all__ = [
    "DOCUMENTS_ROUTE",
    "DOCUMENT_ITEM_ROUTE",
    "HEALTH_ROUTE",
    "RETRY_ROUTE",
    "ROUTES",
    "HandlerResult",
    "RequestDispatcher",
]
