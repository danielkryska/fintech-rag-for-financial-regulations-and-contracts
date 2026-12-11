from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.contracts.dtos import SearchFilters
from rag.retrieve_rerank.repositories.search import ChunkSearchRepository

FILTERS = SearchFilters(
    tenant="acme",
    aclGroups=["/acme/geneva"],
    docClass=None,
    docIds=["doc-1"],
)


class FakeHttpClient:
    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def post(self, url: str, *, json: dict[str, Any]) -> httpx.Response:
        self.calls.append((url, json))
        return self.response


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"opensearch_url": "http://opensearch:9200"}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _repo(response: httpx.Response) -> tuple[ChunkSearchRepository, FakeHttpClient]:
    client = FakeHttpClient(response)
    return (
        ChunkSearchRepository(_settings(), http_client=client),  # type: ignore[arg-type]
        client,
    )


def _hit_payload(chunk_id: str = "0000000000000001") -> dict[str, Any]:
    return {
        "hits": {
            "hits": [
                {
                    "_score": 3.5,
                    "_source": {
                        "chunkId": chunk_id,
                        "parentId": "000000000000000a",
                        "docClass": "general",
                        "entityIds": ["e-1"],
                        "text": "The supplier is not liable for indirect losses.",
                    },
                }
            ]
        }
    }


def test_bm25_query_carries_the_mandatory_filters() -> None:
    repository, client = _repo(httpx.Response(200, json=_hit_payload()))

    hits = asyncio.run(repository.bm25(query="supplier liable", filters=FILTERS, size=20))

    assert len(hits) == 1
    assert hits[0].chunk_id == "0000000000000001"
    assert hits[0].parent_id == "000000000000000a"
    assert hits[0].entity_ids == ("e-1",)
    assert hits[0].doc_class == "general"
    assert hits[0].score == 3.5
    assert hits[0].text == "The supplier is not liable for indirect losses."
    _, body = client.calls[0]
    assert "text" in body["_source"]
    _, body = client.calls[0]
    filters = body["query"]["bool"]["filter"]
    assert {"term": {"tenant": "acme"}} in filters
    assert {"terms": {"aclGroups": ["/acme/geneva"]}} in filters
    assert {"terms": {"docId": ["doc-1"]}} in filters
    assert "multi_match" in body["query"]["bool"]["must"][0]


def test_dense_query_carries_the_same_filters_and_the_vector() -> None:
    repository, client = _repo(httpx.Response(200, json=_hit_payload()))

    asyncio.run(repository.dense(vector=(0.1, 0.2, 0.3), filters=FILTERS, size=20))

    _, body = client.calls[0]
    knn = body["query"]["knn"]["embedding"]
    assert knn["vector"] == [0.1, 0.2, 0.3]
    assert knn["k"] == 20
    assert {"term": {"tenant": "acme"}} in knn["filter"]["bool"]["filter"]
    assert {"terms": {"aclGroups": ["/acme/geneva"]}} in knn["filter"]["bool"]["filter"]
    assert {"terms": {"docId": ["doc-1"]}} in knn["filter"]["bool"]["filter"]


def test_dense_query_carries_the_tuned_ef_search_and_query_timeout() -> None:
    client = FakeHttpClient(httpx.Response(200, json=_hit_payload()))
    repository = ChunkSearchRepository(
        _settings(opensearch_knn_ef_search=80, opensearch_query_timeout_ms=400),
        http_client=client,  # type: ignore[arg-type]
    )

    asyncio.run(repository.dense(vector=(0.1,), filters=FILTERS, size=20))

    _, body = client.calls[0]
    assert body["timeout"] == "400ms"
    assert body["query"]["knn"]["embedding"]["method_parameters"] == {"ef_search": 80}


def test_ef_search_is_never_below_the_candidate_count() -> None:
    client = FakeHttpClient(httpx.Response(200, json=_hit_payload()))
    repository = ChunkSearchRepository(
        _settings(opensearch_knn_ef_search=5),
        http_client=client,  # type: ignore[arg-type]
    )

    asyncio.run(repository.dense(vector=(0.1,), filters=FILTERS, size=20))

    _, body = client.calls[0]
    assert body["query"]["knn"]["embedding"]["method_parameters"] == {"ef_search": 20}


def test_bm25_query_carries_the_query_timeout() -> None:
    repository, client = _repo(httpx.Response(200, json=_hit_payload()))

    asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))

    _, body = client.calls[0]
    assert body["timeout"] == "500ms"


def test_a_doc_class_filter_is_added_when_present() -> None:
    filters = SearchFilters(
        tenant="acme",
        aclGroups=["/acme/geneva"],
        docClass="general",
        docIds=None,
    )
    repository, client = _repo(httpx.Response(200, json=_hit_payload()))

    asyncio.run(repository.bm25(query="q", filters=filters, size=20))

    _, body = client.calls[0]
    assert {"term": {"docClass": "general"}} in body["query"]["bool"]["filter"]


def test_a_server_error_is_transient() -> None:
    repository, _ = _repo(httpx.Response(503, json={"error": "unavailable"}))

    with pytest.raises(TransientError):
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))


def test_a_bad_request_is_permanent() -> None:
    repository, _ = _repo(httpx.Response(400, json={"error": "bad query"}))

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_malformed_response_is_transient() -> None:
    repository, _ = _repo(httpx.Response(200, json={"hits": {}}))

    with pytest.raises(TransientError):
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))


def test_invalid_json_is_transient() -> None:
    repository, _ = _repo(httpx.Response(200, content=b"not-json"))

    with pytest.raises(TransientError):
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))


def test_a_hit_without_a_parent_id_is_transient() -> None:
    payload = {
        "hits": {
            "hits": [
                {"_score": 1.0, "_source": {"chunkId": "0000000000000001"}},
            ]
        }
    }
    repository, _ = _repo(httpx.Response(200, json=payload))

    with pytest.raises(TransientError):
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))


def test_a_non_object_hit_is_transient() -> None:
    payload = {"hits": {"hits": ["not-a-hit"]}}
    repository, _ = _repo(httpx.Response(200, json=payload))

    with pytest.raises(TransientError):
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))


def test_a_non_object_source_is_transient() -> None:
    payload = {"hits": {"hits": [{"_source": "not-an-object"}]}}
    repository, _ = _repo(httpx.Response(200, json=payload))

    with pytest.raises(TransientError):
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))


def test_a_missing_opensearch_url_fails_closed() -> None:
    repository = ChunkSearchRepository(_settings(opensearch_url=""))

    with pytest.raises(PermanentError) as raised:
        asyncio.run(repository.bm25(query="q", filters=FILTERS, size=20))

    assert raised.value.code is ErrorCode.CONFIGURATION
