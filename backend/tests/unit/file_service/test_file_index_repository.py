"""FileIndexRepository: index creation, idempotent writes, and multi_match search."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import respx
from fakes import make_record

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.contracts.dtos import DocumentStatus
from rag.file_service.repositories.file_index import (
    FileIndexRepository,
    build_search_body,
)

BASE = "http://search.test"
INDEX = "rag-files"
INDEX_URL = f"{BASE}/{INDEX}"
SEARCH_URL = f"{BASE}/{INDEX}/_search"
DOC_URL = f"{BASE}/{INDEX}/_doc/doc-1"


def _repository(client: httpx.AsyncClient, *, index: str = INDEX) -> FileIndexRepository:
    settings = Settings(opensearch_url=BASE, file_index_name=index)
    return FileIndexRepository(settings, http_client=client)


def _run(coroutine):
    return asyncio.run(coroutine)


def _search_body(route: respx.Route) -> dict:
    return json.loads(route.calls[0].request.content)


@respx.mock
def test_ensure_index_creates_a_missing_index_once() -> None:
    head_route = respx.head(INDEX_URL).mock(return_value=httpx.Response(404))
    put_route = respx.put(INDEX_URL).mock(return_value=httpx.Response(200))
    repository = _repository(httpx.AsyncClient())

    _run(repository.ensure_index())
    _run(repository.ensure_index())

    assert head_route.call_count == 1
    assert put_route.call_count == 1
    body = json.loads(put_route.calls[0].request.content)
    assert body["mappings"]["properties"]["filename"]["type"] == "text"
    assert body["mappings"]["properties"]["tenant"]["type"] == "keyword"
    assert body["mappings"]["properties"]["aclGroups"]["type"] == "keyword"
    assert body["mappings"]["properties"]["archived"]["type"] == "boolean"


@respx.mock
def test_ensure_index_accepts_an_existing_index() -> None:
    respx.head(INDEX_URL).mock(return_value=httpx.Response(200))
    put_route = respx.put(INDEX_URL).mock(return_value=httpx.Response(200))

    _run(_repository(httpx.AsyncClient()).ensure_index())

    assert not put_route.called


@respx.mock
def test_ensure_index_tolerates_a_concurrent_create() -> None:
    respx.head(INDEX_URL).mock(return_value=httpx.Response(404))
    respx.put(INDEX_URL).mock(
        return_value=httpx.Response(
            400,
            json={"error": {"type": "resource_already_exists_exception"}},
        )
    )

    _run(_repository(httpx.AsyncClient()).ensure_index())


@respx.mock
def test_index_document_upserts_by_doc_id_with_metadata() -> None:
    respx.head(INDEX_URL).mock(return_value=httpx.Response(200))
    write_route = respx.put(DOC_URL).mock(return_value=httpx.Response(201))

    _run(_repository(httpx.AsyncClient()).index_document(make_record()))

    body = json.loads(write_route.calls[0].request.content)
    assert body["docId"] == "doc-1"
    assert body["filename"] == "policy.pdf"
    assert body["tenant"] == "acme"
    assert body["aclGroups"] == ["/acme/geneva"]
    assert body["docClass"] == "regulated"
    assert body["status"] == "UPLOADING"
    assert body["archived"] is False
    assert body["updatedAt"] == "2026-12-02T10:00:00Z"


@respx.mock
def test_index_document_recreates_the_index_then_retries() -> None:
    respx.head(INDEX_URL).mock(return_value=httpx.Response(200))
    respx.put(DOC_URL).mock(side_effect=[httpx.Response(404), httpx.Response(201)])
    respx.put(INDEX_URL).mock(return_value=httpx.Response(200))

    _run(_repository(httpx.AsyncClient()).index_document(make_record()))


@respx.mock
def test_search_sends_multi_match_with_tenant_acl_and_archive_filters() -> None:
    respx.head(INDEX_URL).mock(return_value=httpx.Response(200))
    search_route = respx.post(SEARCH_URL).mock(
        return_value=httpx.Response(
            200,
            json={"hits": {"hits": [{"_id": "doc-1"}, {"_id": "doc-2"}]}},
        )
    )

    ids = _run(
        _repository(httpx.AsyncClient()).search(
            filename_query="policy",
            tenant="acme",
            acl_groups=frozenset({"/acme/geneva", "/acme"}),
            status=DocumentStatus.REGISTERED,
        )
    )

    assert ids == ("doc-1", "doc-2")
    body = _search_body(search_route)
    query = body["query"]["bool"]
    assert query["must"][0]["multi_match"]["query"] == "policy"
    assert query["must"][0]["multi_match"]["fields"] == ["filename"]
    assert {"term": {"tenant": "acme"}} in query["filter"]
    assert {"terms": {"aclGroups": ["/acme", "/acme/geneva"]}} in query["filter"]
    assert {"term": {"archived": False}} in query["filter"]
    assert {"term": {"status": "REGISTERED"}} in query["filter"]
    assert body["_source"] is False


def test_build_search_body_can_omit_the_status_filter() -> None:
    body = build_search_body(
        filename_query="policy",
        tenant="acme",
        acl_groups=frozenset({"/acme/geneva"}),
        status=None,
    )

    filters = body["query"]["bool"]["filter"]
    assert not any("status" in list(entry.get("term", {})) for entry in filters)


@respx.mock
def test_search_server_error_is_transient() -> None:
    respx.head(INDEX_URL).mock(return_value=httpx.Response(200))
    respx.post(SEARCH_URL).mock(return_value=httpx.Response(503))

    with pytest.raises(TransientError):
        _run(
            _repository(httpx.AsyncClient()).search(
                filename_query="policy",
                tenant="acme",
                acl_groups=frozenset({"/acme/geneva"}),
                status=None,
            )
        )


def test_search_without_acl_groups_fails_closed() -> None:
    with pytest.raises(PermanentError) as caught:
        _run(
            _repository(httpx.AsyncClient()).search(
                filename_query="policy",
                tenant="acme",
                acl_groups=frozenset(),
                status=None,
            )
        )

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING


def test_missing_opensearch_url_is_a_configuration_error() -> None:
    settings = Settings(opensearch_url=None, file_index_name=INDEX)
    repository = FileIndexRepository(settings)

    with pytest.raises(PermanentError) as caught:
        _run(repository.ensure_index())

    assert caught.value.code == ErrorCode.CONFIGURATION
