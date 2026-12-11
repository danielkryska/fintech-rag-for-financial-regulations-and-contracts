"""Read side of the ``rag-chunks`` index: BM25 and dense k-NN.

Both queries carry the same mandatory filter clauses and read only the fields
needed for fusion: chunk id, parent id, document class, entity ids, and score.
The chunk text is fetched later by the context builder.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.contracts.dtos import SearchFilters
from rag.retrieve_rerank.business.models import SearchHit

_HTTP_BAD_REQUEST = 400
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500

_SOURCE_FIELDS = ("chunkId", "parentId", "docClass", "entityIds", "text")


class ChunkSearchRepository:
    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = (settings.opensearch_url or "").rstrip("/")
        self._index = settings.chunks_index_alias
        self._timeout_seconds = settings.opensearch_timeout_seconds
        self._ef_search = settings.opensearch_knn_ef_search
        self._query_timeout_ms = settings.opensearch_query_timeout_ms
        self._http_client = http_client

    async def bm25(
        self,
        *,
        query: str,
        filters: SearchFilters,
        size: int,
    ) -> list[SearchHit]:
        body = _bm25_body(query, filters, size, self._query_timeout_ms)
        return await self._search(body)

    async def dense(
        self,
        *,
        vector: Sequence[float],
        filters: SearchFilters,
        size: int,
    ) -> list[SearchHit]:
        body = _dense_body(vector, filters, size, self._ef_search, self._query_timeout_ms)
        return await self._search(body)

    async def _search(self, body: dict[str, Any]) -> list[SearchHit]:
        response = await self._request(body)
        return _hits(response)

    async def _request(self, body: dict[str, Any]) -> httpx.Response:
        if not self._base_url:
            raise PermanentError(ErrorCode.CONFIGURATION, "the chunks index is not configured")
        url = f"{self._base_url}/{self._index}/_search"
        try:
            if self._http_client is not None:
                response = await self._http_client.post(url, json=body)
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(url, json=body)
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the chunks index is unavailable",
                cause=exc,
            ) from exc
        if response.status_code == _HTTP_TOO_MANY_REQUESTS or (
            response.status_code >= _HTTP_SERVER_ERROR
        ):
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the chunks index is unavailable",
            )
        if response.status_code >= _HTTP_BAD_REQUEST:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the chunks index rejected the query",
            )
        return response


def _filter_clauses(filters: SearchFilters) -> list[dict[str, Any]]:
    clauses: list[dict[str, Any]] = [
        {"term": {"tenant": filters.tenant}},
        {"terms": {"aclGroups": list(filters.aclGroups)}},
    ]
    if filters.docClass is not None:
        clauses.append({"term": {"docClass": filters.docClass}})
    if filters.docIds:
        clauses.append({"terms": {"docId": list(filters.docIds)}})
    return clauses


def _bm25_body(
    query: str,
    filters: SearchFilters,
    size: int,
    query_timeout_ms: int,
) -> dict[str, Any]:
    return {
        "size": size,
        "timeout": f"{query_timeout_ms}ms",
        "_source": list(_SOURCE_FIELDS),
        "query": {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": query,
                            "fields": ["text", "title^2"],
                            "minimum_should_match": "30%",
                        }
                    }
                ],
                "filter": _filter_clauses(filters),
            }
        },
    }


def _dense_body(
    vector: Sequence[float],
    filters: SearchFilters,
    size: int,
    ef_search: int,
    query_timeout_ms: int,
) -> dict[str, Any]:
    return {
        "size": size,
        "timeout": f"{query_timeout_ms}ms",
        "_source": list(_SOURCE_FIELDS),
        "query": {
            "knn": {
                "embedding": {
                    "vector": [float(value) for value in vector],
                    "k": size,
                    "method_parameters": {"ef_search": max(ef_search, size)},
                    "filter": {"bool": {"filter": _filter_clauses(filters)}},
                }
            }
        },
    }


def _hits(response: httpx.Response) -> list[SearchHit]:
    payload = _json_object(response)
    wrapper = payload.get("hits")
    raw_hits = wrapper.get("hits") if isinstance(wrapper, dict) else None
    if not isinstance(raw_hits, list):
        raise _malformed()
    hits: list[SearchHit] = []
    for raw in raw_hits:
        if not isinstance(raw, dict):
            raise _malformed()
        source = raw.get("_source")
        if not isinstance(source, dict):
            raise _malformed()
        chunk_id = source.get("chunkId")
        parent_id = source.get("parentId")
        if not isinstance(chunk_id, str) or not isinstance(parent_id, str):
            raise _malformed()
        doc_class = source.get("docClass")
        raw_entities = source.get("entityIds")
        entity_ids = (
            tuple(str(entity) for entity in raw_entities) if isinstance(raw_entities, list) else ()
        )
        score = raw.get("_score")
        text = source.get("text")
        hits.append(
            SearchHit(
                chunk_id=chunk_id,
                parent_id=parent_id,
                doc_class=doc_class if isinstance(doc_class, str) else "",
                entity_ids=entity_ids,
                score=float(score) if isinstance(score, (int, float)) else 0.0,
                text=text if isinstance(text, str) else "",
            )
        )
    return hits


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise _malformed(exc) from exc
    if not isinstance(payload, dict):
        raise _malformed()
    return payload


def _malformed(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the chunks index returned an unexpected response",
        cause=cause,
    )
