"""The ``rag-chunks`` OpenSearch index written by the index writer.

The physical index ``rag-chunks-v<n>`` is created from the packaged template
and exposed through the read alias ``rag-chunks`` and the write alias
``rag-chunks-write``. Bulk requests stay within 500 actions and 5 MB; only the
last request of a document batch waits for a refresh, so ``INDEXED`` means
searchable. Item errors are returned, never raised, so the unit of work can
refuse to mark the document indexed.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import httpx

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.index_writer.models import IndexAction

_HTTP_OK = 200
_HTTP_BAD_REQUEST = 400
_HTTP_NOT_FOUND = 404
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500
_ALREADY_EXISTS = "resource_already_exists_exception"

BULK_MAX_ACTIONS = 500
BULK_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_TEMPLATE_PACKAGE = "rag.workers.index_writer.data"
DEFAULT_TEMPLATE_NAME = "index_template.json"
_NDJSON_CONTENT_TYPE = "application/x-ndjson"


@dataclass(frozen=True, slots=True)
class BulkResult:
    indexed: int
    errors: int


@dataclass(frozen=True, slots=True)
class RebuildResult:
    old_index: str
    new_index: str
    keep_days: int


def load_index_template(path: str | Path | None = None) -> dict[str, Any]:
    try:
        if path is not None:
            text = Path(path).read_text(encoding="utf-8")
        else:
            text = (
                resources.files(DEFAULT_TEMPLATE_PACKAGE)
                .joinpath(DEFAULT_TEMPLATE_NAME)
                .read_text(encoding="utf-8")
            )
        payload: Any = json.loads(text)
    except (OSError, ValueError, ModuleNotFoundError) as exc:
        raise PermanentError(
            ErrorCode.CONFIGURATION,
            "the index template is unreadable",
            cause=exc,
        ) from exc
    if not isinstance(payload, dict):
        raise PermanentError(ErrorCode.CONFIGURATION, "the index template is not an object")
    return payload


def build_create_body(
    template: dict[str, Any],
    *,
    replicas: int,
    refresh_interval: str = "1s",
) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(json.dumps(template))
    settings = body.setdefault("settings", {})
    index_settings = settings.setdefault("index", {})
    index_settings["number_of_replicas"] = replicas
    index_settings["refresh_interval"] = refresh_interval
    return body


def encode_action(action: IndexAction) -> bytes:
    action_line = json.dumps(
        {"index": {"_id": action.chunk_id}},
        separators=(",", ":"),
    ).encode("utf-8")
    document_line = json.dumps(
        action.document,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return action_line + b"\n" + document_line + b"\n"


def split_bulk_actions(
    actions: Sequence[IndexAction],
    *,
    max_actions: int = BULK_MAX_ACTIONS,
    max_bytes: int = BULK_MAX_BYTES,
) -> list[tuple[bytes, int]]:
    batches: list[tuple[bytes, int]] = []
    current = bytearray()
    count = 0
    for action in actions:
        encoded = encode_action(action)
        if len(encoded) > max_bytes:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "a chunk index action exceeds the bulk size limit",
            )
        if count and (count >= max_actions or len(current) + len(encoded) > max_bytes):
            batches.append((bytes(current), count))
            current = bytearray()
            count = 0
        current.extend(encoded)
        count += 1
    if count:
        batches.append((bytes(current), count))
    return batches


class OpenSearchRepository:
    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        template: dict[str, Any] | None = None,
    ) -> None:
        self._base_url = (settings.opensearch_url or "").rstrip("/")
        self._read_alias = settings.chunks_index_alias
        self._write_alias = settings.chunks_index_write_alias
        self._version = settings.chunks_index_version
        self._replicas = settings.resolved_index_replicas
        self._old_index_retention_days = settings.index_old_version_retention_days
        self._template = template or load_index_template(settings.index_template_path or None)
        self._timeout_seconds = settings.opensearch_timeout_seconds
        self._http_client = http_client
        self._ensured = False

    @property
    def physical_index(self) -> str:
        return f"{self._read_alias}-v{self._version}"

    def physical_index_for(self, version: int) -> str:
        return f"{self._read_alias}-v{version}"

    async def ensure_index(self) -> None:
        self._require_configured()
        if self._ensured:
            return
        head = await self._request("HEAD", f"/{self._write_alias}")
        if head.status_code == _HTTP_OK:
            self._ensured = True
            return
        if head.status_code != _HTTP_NOT_FOUND:
            _raise_index_error(head)
        await self._create_index()
        self._ensured = True

    async def _create_index(self) -> None:
        body = build_create_body(self._template, replicas=self._replicas)
        put = await self._request("PUT", f"/{self.physical_index}", json_body=body)
        if put.status_code >= _HTTP_BAD_REQUEST and not _already_exists(put):
            _raise_index_error(put)
        await self._add_aliases(self.physical_index)

    async def _add_aliases(self, index: str) -> None:
        actions = [
            {"add": {"index": index, "alias": self._read_alias}},
            {"add": {"index": index, "alias": self._write_alias, "is_write_index": True}},
        ]
        response = await self._request("POST", "/_aliases", json_body={"actions": actions})
        if response.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(response)

    async def bulk_index(
        self,
        actions: Sequence[IndexAction],
        *,
        wait_for_last: bool,
    ) -> BulkResult:
        await self.ensure_index()
        batches = split_bulk_actions(actions)
        indexed = 0
        errors = 0
        for position, (body, _) in enumerate(batches):
            wait_for = wait_for_last and position == len(batches) - 1
            response = await self._bulk_request(self._write_alias, body, wait_for)
            if response.status_code == _HTTP_NOT_FOUND:
                self._ensured = False
                await self.ensure_index()
                response = await self._bulk_request(self._write_alias, body, wait_for)
            if response.status_code >= _HTTP_BAD_REQUEST:
                _raise_index_error(response)
            result = _bulk_result(response)
            indexed += result.indexed
            errors += result.errors
        return BulkResult(indexed=indexed, errors=errors)

    async def _bulk_request(
        self,
        target: str,
        body: bytes,
        wait_for: bool,
    ) -> httpx.Response:
        refresh = "wait_for" if wait_for else "false"
        return await self._request(
            "POST",
            f"/{target}/_bulk?refresh={refresh}",
            content=body,
            headers={"Content-Type": _NDJSON_CONTENT_TYPE},
        )

    async def delete_old_versions(self, *, doc_id: str, version: int) -> int:
        await self.ensure_index()
        body = {
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"docId": doc_id}},
                        {"range": {"docVersion": {"lt": version}}},
                    ]
                }
            }
        }
        path = f"/{self._write_alias}/_delete_by_query?refresh=true&conflicts=proceed"
        response = await self._request("POST", path, json_body=body)
        if response.status_code == _HTTP_NOT_FOUND:
            self._ensured = False
            await self.ensure_index()
            response = await self._request("POST", path, json_body=body)
        if response.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(response)
        payload = _json_object(response, "the delete-by-query response is malformed")
        deleted = payload.get("deleted", 0)
        return int(deleted) if isinstance(deleted, int) else 0

    async def rebuild_index(
        self,
        *,
        new_version: int,
        actions: Sequence[IndexAction],
    ) -> RebuildResult:
        self._require_configured()
        if new_version <= self._version:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the rebuild version must be newer than the current version",
            )
        old_index = self.physical_index
        new_index = self.physical_index_for(new_version)
        body = build_create_body(self._template, replicas=0, refresh_interval="-1")
        put = await self._request("PUT", f"/{new_index}", json_body=body)
        if put.status_code >= _HTTP_BAD_REQUEST and not _already_exists(put):
            _raise_index_error(put)
        for bulk_body, _ in split_bulk_actions(actions):
            response = await self._bulk_request(new_index, bulk_body, wait_for=False)
            if response.status_code >= _HTTP_BAD_REQUEST:
                _raise_index_error(response)
            if _bulk_result(response).errors:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the rebuild bulk index reported item errors",
                )
        restore = {"index": {"refresh_interval": "1s", "number_of_replicas": self._replicas}}
        restored = await self._request("PUT", f"/{new_index}/_settings", json_body=restore)
        if restored.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(restored)
        await self._swap_aliases(old_index=old_index, new_index=new_index)
        await self._verify_aliases(new_index)
        self._version = new_version
        self._ensured = True
        return RebuildResult(
            old_index=old_index,
            new_index=new_index,
            keep_days=self._old_index_retention_days,
        )

    async def _swap_aliases(self, *, old_index: str, new_index: str) -> None:
        actions = [
            {"remove": {"index": old_index, "alias": self._read_alias}},
            {"add": {"index": new_index, "alias": self._read_alias}},
            {"remove": {"index": old_index, "alias": self._write_alias}},
            {"add": {"index": new_index, "alias": self._write_alias, "is_write_index": True}},
        ]
        response = await self._request("POST", "/_aliases", json_body={"actions": actions})
        if response.status_code >= _HTTP_BAD_REQUEST:
            _raise_index_error(response)

    async def _verify_aliases(self, index: str) -> None:
        for alias in (self._read_alias, self._write_alias):
            response = await self._request("GET", f"/_alias/{alias}")
            if response.status_code == _HTTP_NOT_FOUND:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "an index alias is missing after the rebuild",
                )
            if response.status_code >= _HTTP_BAD_REQUEST:
                _raise_index_error(response)
            payload = _json_object(response, "the alias response is malformed")
            if set(payload) != {index}:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "an index alias did not point at the rebuilt index",
                )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        self._require_configured()
        url = f"{self._base_url}{path}"
        try:
            if self._http_client is not None:
                return await self._http_client.request(
                    method,
                    url,
                    json=json_body,
                    content=content,
                    headers=headers,
                )
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                return await client.request(
                    method,
                    url,
                    json=json_body,
                    content=content,
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the chunks index is unavailable",
                cause=exc,
            ) from exc

    def _require_configured(self) -> None:
        if not self._base_url:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the chunks index is not configured",
            )


def _bulk_result(response: httpx.Response) -> BulkResult:
    payload = _json_object(response, "the bulk response is malformed")
    items = payload.get("items")
    if not isinstance(items, list):
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the bulk response has no item results",
        )
    errors = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        if any(
            isinstance(outcome, dict) and outcome.get("error") is not None
            for outcome in item.values()
        ):
            errors += 1
    return BulkResult(indexed=len(items), errors=errors)


def _json_object(response: httpx.Response, message: str) -> dict[str, Any]:
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, message, cause=exc) from exc
    if not isinstance(payload, dict):
        raise TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, message)
    return payload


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
    if response.status_code == _HTTP_TOO_MANY_REQUESTS or response.status_code >= (
        _HTTP_SERVER_ERROR
    ):
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the chunks index is unavailable",
        )
    raise PermanentError(
        ErrorCode.CONFIGURATION,
        "the chunks index rejected the request",
    )
