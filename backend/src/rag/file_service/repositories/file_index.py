"""OpenSearch repository for the ``rag-files`` file-name index.

The index is a candidate generator, never a source of truth: DynamoDB records
are re-read and re-filtered by the service. Documents are identified by
``docId`` so create, rename, status changes, and archival are idempotent
overwrites; archival sets ``archived = true`` and never deletes the index entry.

The index is created lazily and idempotently. ``OPENSEARCH_URL``/``FILE_INDEX_NAME``
come from settings. Locally the security plugin is disabled; a deployed domain
that enables IAM or fine-grained auth needs request signing, which is a step-9
infrastructure decision.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.contracts.dtos import DocumentStatus
from rag.file_service.models import DocumentRecord
from rag.file_service.repositories.documents import to_iso

_HTTP_OK = 200
_HTTP_CREATED = 201
_HTTP_NOT_FOUND = 404
_HTTP_BAD_REQUEST = 400
_HTTP_SERVER_ERROR = 500
_DEFAULT_TIMEOUT_SECONDS = 5.0
_SEARCH_SIZE = 100
_ALREADY_EXISTS = "resource_already_exists_exception"

INDEX_DEFINITION: dict[str, Any] = {
    "settings": {"index": {"number_of_shards": 1, "number_of_replicas": 0}},
    "mappings": {
        "properties": {
            "docId": {"type": "keyword"},
            "version": {"type": "integer"},
            "filename": {
                "type": "text",
                "analyzer": "standard",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "tenant": {"type": "keyword"},
            "aclGroups": {"type": "keyword"},
            "docClass": {"type": "keyword"},
            "status": {"type": "keyword"},
            "archived": {"type": "boolean"},
            "updatedAt": {"type": "date"},
        }
    },
}


class FileIndexRepository:
    """Owns every OpenSearch call: index creation, writes, and name search."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = (settings.opensearch_url or "").rstrip("/")
        self._index_name = settings.file_index_name
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds
        self._ensured = False

    async def ensure_index(self) -> None:
        """Create the index with its mapping if it does not exist (idempotent)."""
        self._require_configured()
        if self._ensured:
            return
        head = await self._request("HEAD", f"/{self._index_name}")
        if head.status_code == _HTTP_NOT_FOUND:
            put = await self._request("PUT", f"/{self._index_name}", json_body=INDEX_DEFINITION)
            if put.status_code >= _HTTP_BAD_REQUEST and not _already_exists(put):
                _raise_index_error(put)
        elif head.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(head)
        self._ensured = True

    async def index_document(self, record: DocumentRecord) -> None:
        """Upsert the metadata document, keyed by ``docId``."""
        await self.ensure_index()
        body = build_index_document(record)
        path = f"/{self._index_name}/_doc/{quote(record.doc_id, safe='')}"
        response = await self._request("PUT", path, json_body=body)
        if response.status_code == _HTTP_NOT_FOUND:
            self._ensured = False
            await self.ensure_index()
            response = await self._request("PUT", path, json_body=body)
        if response.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(response)

    async def search(
        self,
        *,
        filename_query: str,
        tenant: str,
        acl_groups: frozenset[str],
        status: DocumentStatus | None,
    ) -> tuple[str, ...]:
        """Return candidate ``docId`` values for a file-name query."""
        if not acl_groups:
            raise PermanentError(ErrorCode.ENTITLEMENT_MISSING, "no ACL groups to search")
        await self.ensure_index()
        body = build_search_body(
            filename_query=filename_query,
            tenant=tenant,
            acl_groups=acl_groups,
            status=status,
        )
        path = f"/{self._index_name}/_search"
        response = await self._request("POST", path, json_body=body)
        if response.status_code == _HTTP_NOT_FOUND:
            self._ensured = False
            await self.ensure_index()
            response = await self._request("POST", path, json_body=body)
        if response.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(response)
        return _hit_ids(response)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        self._require_configured()
        url = f"{self._base_url}{path}"
        try:
            if self._http_client is not None:
                return await self._http_client.request(method, url, json=json_body)
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                return await client.request(method, url, json=json_body)
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the file name index is unavailable",
                cause=exc,
            ) from exc

    def _require_configured(self) -> None:
        if not self._base_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the file name index is not configured",
            )


def build_index_document(record: DocumentRecord) -> dict[str, Any]:
    """Render the index document for one metadata record."""
    return {
        "docId": record.doc_id,
        "version": record.version,
        "filename": record.filename,
        "tenant": record.tenant,
        "aclGroups": list(record.acl_groups),
        "docClass": record.doc_class,
        "status": str(record.status),
        "archived": record.archived,
        "updatedAt": to_iso(record.updated_at),
    }


def build_search_body(
    *,
    filename_query: str,
    tenant: str,
    acl_groups: frozenset[str],
    status: DocumentStatus | None,
) -> dict[str, Any]:
    """Build the ``multi_match`` query with mandatory tenant/ACL/archive filters."""
    filters: list[dict[str, Any]] = [
        {"term": {"tenant": tenant}},
        {"terms": {"aclGroups": sorted(acl_groups)}},
        {"term": {"archived": False}},
    ]
    if status is not None:
        filters.append({"term": {"status": str(status)}})
    return {
        "size": _SEARCH_SIZE,
        "_source": False,
        "query": {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": filename_query,
                            "fields": ["filename"],
                            "type": "best_fields",
                        }
                    }
                ],
                "filter": filters,
            }
        },
    }


def _hit_ids(response: httpx.Response) -> tuple[str, ...]:
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the file name index response is malformed",
            cause=exc,
        ) from exc
    if not isinstance(payload, dict):
        return ()
    hits = payload.get("hits")
    if not isinstance(hits, dict):
        return ()
    entries = hits.get("hits")
    if not isinstance(entries, list):
        return ()
    identifiers: list[str] = []
    for entry in entries:
        if isinstance(entry, dict):
            identifier = entry.get("_id")
            if isinstance(identifier, str) and identifier:
                identifiers.append(identifier)
    return tuple(identifiers)


def _already_exists(response: httpx.Response) -> bool:
    try:
        payload: Any = response.json()
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    error = payload.get("error")
    return isinstance(error, dict) and error.get("type") == _ALREADY_EXISTS


def _raise_index_error(response: httpx.Response) -> None:
    if response.status_code >= _HTTP_SERVER_ERROR:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the file name index is unavailable",
        )
    raise PermanentError(
        ErrorCode.CONFIGURATION,
        "the file name index rejected the request",
    )
