from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import respx

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.index_writer.models import IndexAction
from rag.index_writer.repositories.opensearch import (
    BulkResult,
    OpenSearchRepository,
    build_create_body,
    encode_action,
    load_index_template,
    split_bulk_actions,
)

BASE = "http://search.test"
READ_ALIAS = "rag-chunks"
WRITE_ALIAS = "rag-chunks-write"
PHYSICAL = "rag-chunks-v1"
ALIASES_URL = f"{BASE}/_aliases"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "opensearch_url": BASE,
        "chunks_index_alias": READ_ALIAS,
        "chunks_index_write_alias": WRITE_ALIAS,
        "chunks_index_version": 1,
        "index_number_of_replicas": 0,
        "opensearch_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return Settings(**values)


def _repository(client: httpx.AsyncClient, **overrides: object) -> OpenSearchRepository:
    return OpenSearchRepository(_settings(**overrides), http_client=client)


def _action(index: int, text: str = "x") -> IndexAction:
    return IndexAction(chunk_id=f"c{index}", document={"chunkId": f"c{index}", "text": text})


def _bulk_response(count: int = 1, *, error: bool = False) -> httpx.Response:
    item: dict[str, object] = {"status": 201}
    if error:
        item = {"status": 400, "error": {"type": "mapper_parsing_exception"}}
    return httpx.Response(200, json={"errors": error, "items": [{"index": item}] * count})


def test_the_template_matches_architecture_section_6_1() -> None:
    template = load_index_template()

    index = template["settings"]["index"]
    assert index["knn"] is True
    assert index["number_of_shards"] == 1
    assert index["number_of_replicas"] == 0
    assert index["refresh_interval"] == "1s"

    analyzer = template["settings"]["analysis"]["analyzer"]["rag_english"]
    assert analyzer["tokenizer"] == "standard"
    assert analyzer["filter"] == [
        "english_possessive",
        "lowercase",
        "english_stop",
        "english_stemmer",
    ]

    mappings = template["mappings"]
    assert mappings["dynamic"] == "strict"
    properties = mappings["properties"]
    assert properties["text"]["type"] == "text"
    assert properties["text"]["analyzer"] == "rag_english"
    assert properties["title"]["type"] == "text"
    assert properties["title"]["analyzer"] == "rag_english"
    embedding = properties["embedding"]
    assert embedding["type"] == "knn_vector"
    assert embedding["dimension"] == 1024
    method = embedding["method"]
    assert method["name"] == "hnsw"
    assert method["engine"] == "lucene"
    assert method["space_type"] == "cosinesimil"
    assert method["parameters"] == {"m": 16, "ef_construction": 128}
    for name in (
        "tenant",
        "aclGroups",
        "docClass",
        "docId",
        "parentId",
        "entityIds",
        "chunkId",
        "docVersion",
        "sectionPath",
        "contentHash",
        "embeddingModel",
    ):
        assert name in properties
    assert properties["docVersion"]["type"] == "integer"
    assert properties["pageStart"]["type"] == "integer"
    assert properties["pageEnd"]["type"] == "integer"


def test_prod_replicas_and_rebuild_settings_are_overlaid() -> None:
    template = load_index_template()

    prod = build_create_body(template, replicas=2)
    rebuild = build_create_body(template, replicas=0, refresh_interval="-1")

    assert prod["settings"]["index"]["number_of_replicas"] == 2
    assert prod["settings"]["index"]["refresh_interval"] == "1s"
    assert rebuild["settings"]["index"]["number_of_replicas"] == 0
    assert rebuild["settings"]["index"]["refresh_interval"] == "-1"
    assert template["settings"]["index"]["number_of_replicas"] == 0


def test_the_resolved_replicas_follow_the_environment() -> None:
    assert Settings(app_env="local").resolved_index_replicas == 0
    assert Settings(app_env="prod").resolved_index_replicas == 2
    assert Settings(app_env="prod", index_number_of_replicas=1).resolved_index_replicas == 1


def test_split_bulk_actions_respects_the_action_limit() -> None:
    batches = split_bulk_actions([_action(index) for index in range(501)])

    assert [count for _, count in batches] == [500, 1]
    assert b"".join(body for body, _ in batches) == b"".join(
        _encoded(action) for action in (_action(index) for index in range(501))
    )


def test_split_bulk_actions_respects_the_byte_limit() -> None:
    actions = [_action(index, text="x" * 300) for index in range(5)]

    batches = split_bulk_actions(actions, max_bytes=1_000)

    assert all(len(body) <= 1_000 for body, _ in batches)
    assert sum(count for _, count in batches) == len(actions)
    assert len(batches) > 1


def test_a_single_action_over_the_byte_limit_is_permanent() -> None:
    with pytest.raises(PermanentError) as caught:
        split_bulk_actions([_action(1, text="x" * 100)], max_bytes=10)

    assert caught.value.code is ErrorCode.CONFIGURATION


def _encoded(action: IndexAction) -> bytes:
    return encode_action(action)


@respx.mock
def test_ensure_index_creates_the_physical_index_and_both_aliases() -> None:
    head = respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(404))
    put = respx.put(f"{BASE}/{PHYSICAL}").mock(return_value=httpx.Response(200))
    aliases = respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))
    repository = _repository(httpx.AsyncClient())

    asyncio.run(repository.ensure_index())
    asyncio.run(repository.ensure_index())

    assert head.call_count == 1
    body = json.loads(put.calls[0].request.content)
    assert body["mappings"]["dynamic"] == "strict"
    assert body["settings"]["index"]["number_of_replicas"] == 0
    actions = json.loads(aliases.calls[0].request.content)["actions"]
    assert actions == [
        {"add": {"index": PHYSICAL, "alias": READ_ALIAS}},
        {"add": {"index": PHYSICAL, "alias": WRITE_ALIAS, "is_write_index": True}},
    ]
    assert aliases.call_count == 1


@respx.mock
def test_ensure_index_uses_two_replicas_in_prod() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(404))
    put = respx.put(f"{BASE}/{PHYSICAL}").mock(return_value=httpx.Response(200))
    respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))

    asyncio.run(
        _repository(
            httpx.AsyncClient(),
            app_env="prod",
            index_number_of_replicas=None,
        ).ensure_index()
    )

    body = json.loads(put.calls[0].request.content)
    assert body["settings"]["index"]["number_of_replicas"] == 2


@respx.mock
def test_ensure_index_accepts_an_existing_alias() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    put = respx.put(f"{BASE}/{PHYSICAL}").mock(return_value=httpx.Response(200))

    asyncio.run(_repository(httpx.AsyncClient()).ensure_index())

    assert not put.called


@respx.mock
def test_ensure_index_tolerates_a_concurrent_create() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(404))
    respx.put(f"{BASE}/{PHYSICAL}").mock(
        return_value=httpx.Response(
            400,
            json={"error": {"type": "resource_already_exists_exception"}},
        )
    )
    respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))

    asyncio.run(_repository(httpx.AsyncClient()).ensure_index())


@respx.mock
def test_bulk_index_sends_ndjson_and_checks_item_errors() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    route = respx.post(f"{BASE}/{WRITE_ALIAS}/_bulk?refresh=false").mock(
        return_value=_bulk_response(error=True)
    )

    result = asyncio.run(
        _repository(httpx.AsyncClient()).bulk_index([_action(1)], wait_for_last=False)
    )

    assert result == BulkResult(indexed=1, errors=1)
    assert route.calls[0].request.content == (
        b'{"index":{"_id":"c1"}}\n{"chunkId":"c1","text":"x"}\n'
    )


@respx.mock
def test_bulk_index_waits_for_refresh_on_the_last_batch() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    route = respx.post(f"{BASE}/{WRITE_ALIAS}/_bulk?refresh=wait_for").mock(
        return_value=_bulk_response()
    )

    result = asyncio.run(
        _repository(httpx.AsyncClient()).bulk_index([_action(1)], wait_for_last=True)
    )

    assert result == BulkResult(indexed=1, errors=0)
    assert route.call_count == 1


@respx.mock
def test_bulk_index_splits_five_hundred_actions_and_only_the_last_waits() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    route = respx.route(
        method="POST",
        url__regex=rf"{BASE}/{WRITE_ALIAS}/_bulk\?refresh=(false|wait_for)",
    ).mock(return_value=_bulk_response())

    asyncio.run(
        _repository(httpx.AsyncClient()).bulk_index(
            [_action(index) for index in range(501)],
            wait_for_last=True,
        )
    )

    assert [str(call.request.url) for call in route.calls] == [
        f"{BASE}/{WRITE_ALIAS}/_bulk?refresh=false",
        f"{BASE}/{WRITE_ALIAS}/_bulk?refresh=wait_for",
    ]


@respx.mock
def test_bulk_index_recreates_a_missing_index_and_retries() -> None:
    head = respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    respx.put(f"{BASE}/{PHYSICAL}").mock(return_value=httpx.Response(200))
    respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))
    route = respx.post(f"{BASE}/{WRITE_ALIAS}/_bulk?refresh=false").mock(
        side_effect=[httpx.Response(404), _bulk_response()]
    )

    result = asyncio.run(
        _repository(httpx.AsyncClient()).bulk_index([_action(1)], wait_for_last=False)
    )

    assert result.errors == 0
    assert route.call_count == 2
    assert head.call_count == 2


@respx.mock
def test_a_server_error_is_transient_and_a_client_error_is_permanent() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    route = respx.post(f"{BASE}/{WRITE_ALIAS}/_bulk?refresh=false").mock(
        return_value=httpx.Response(503)
    )

    with pytest.raises(TransientError):
        asyncio.run(_repository(httpx.AsyncClient()).bulk_index([_action(1)], wait_for_last=False))

    route.mock(return_value=httpx.Response(400))
    with pytest.raises(PermanentError):
        asyncio.run(_repository(httpx.AsyncClient()).bulk_index([_action(1)], wait_for_last=False))


@respx.mock
def test_delete_old_versions_filters_by_doc_and_version() -> None:
    respx.head(f"{BASE}/{WRITE_ALIAS}").mock(return_value=httpx.Response(200))
    route = respx.post(
        f"{BASE}/{WRITE_ALIAS}/_delete_by_query?refresh=true&conflicts=proceed"
    ).mock(return_value=httpx.Response(200, json={"deleted": 3}))

    deleted = asyncio.run(
        _repository(httpx.AsyncClient()).delete_old_versions(doc_id="doc-1", version=2)
    )

    assert deleted == 3
    body = json.loads(route.calls[0].request.content)
    assert body["query"]["bool"]["filter"] == [
        {"term": {"docId": "doc-1"}},
        {"range": {"docVersion": {"lt": 2}}},
    ]


@respx.mock
def test_rebuild_restores_settings_and_swaps_both_aliases_in_one_call() -> None:
    create = respx.put(f"{BASE}/rag-chunks-v2").mock(return_value=httpx.Response(200))
    bulk = respx.post(f"{BASE}/rag-chunks-v2/_bulk?refresh=false").mock(
        return_value=_bulk_response()
    )
    restore = respx.put(f"{BASE}/rag-chunks-v2/_settings").mock(return_value=httpx.Response(200))
    aliases = respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))
    read_alias = respx.get(f"{BASE}/_alias/{READ_ALIAS}").mock(
        return_value=httpx.Response(200, json={"rag-chunks-v2": {"aliases": {READ_ALIAS: {}}}})
    )
    write_alias = respx.get(f"{BASE}/_alias/{WRITE_ALIAS}").mock(
        return_value=httpx.Response(200, json={"rag-chunks-v2": {"aliases": {WRITE_ALIAS: {}}}})
    )
    repository = _repository(httpx.AsyncClient())

    result = asyncio.run(
        repository.rebuild_index(
            new_version=2,
            actions=[_action(1)],
        )
    )

    assert result.old_index == PHYSICAL
    assert result.new_index == "rag-chunks-v2"
    assert result.keep_days == 7
    create_body = json.loads(create.calls[0].request.content)
    assert create_body["settings"]["index"]["refresh_interval"] == "-1"
    assert create_body["settings"]["index"]["number_of_replicas"] == 0
    assert bulk.call_count == 1
    restore_body = json.loads(restore.calls[0].request.content)
    assert restore_body["index"] == {
        "refresh_interval": "1s",
        "number_of_replicas": 0,
    }
    actions = json.loads(aliases.calls[0].request.content)["actions"]
    assert actions == [
        {"remove": {"index": PHYSICAL, "alias": READ_ALIAS}},
        {"add": {"index": "rag-chunks-v2", "alias": READ_ALIAS}},
        {"remove": {"index": PHYSICAL, "alias": WRITE_ALIAS}},
        {
            "add": {
                "index": "rag-chunks-v2",
                "alias": WRITE_ALIAS,
                "is_write_index": True,
            }
        },
    ]
    assert aliases.call_count == 1
    assert read_alias.call_count == 1
    assert write_alias.call_count == 1
    assert repository.physical_index == "rag-chunks-v2"


@respx.mock
def test_rebuild_refuses_to_reuse_the_current_version() -> None:
    repository = _repository(httpx.AsyncClient())

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.rebuild_index(new_version=1, actions=[]))

    assert caught.value.code is ErrorCode.CONFIGURATION


@respx.mock
def test_rebuild_fails_closed_when_an_alias_did_not_swap() -> None:
    respx.put(f"{BASE}/rag-chunks-v2").mock(return_value=httpx.Response(200))
    respx.post(f"{BASE}/rag-chunks-v2/_bulk?refresh=false").mock(return_value=_bulk_response())
    respx.put(f"{BASE}/rag-chunks-v2/_settings").mock(return_value=httpx.Response(200))
    respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))
    respx.get(f"{BASE}/_alias/{READ_ALIAS}").mock(
        return_value=httpx.Response(200, json={PHYSICAL: {"aliases": {READ_ALIAS: {}}}})
    )
    respx.get(f"{BASE}/_alias/{WRITE_ALIAS}").mock(
        return_value=httpx.Response(200, json={"rag-chunks-v2": {"aliases": {WRITE_ALIAS: {}}}})
    )
    repository = _repository(httpx.AsyncClient())

    with pytest.raises(TransientError):
        asyncio.run(repository.rebuild_index(new_version=2, actions=[_action(1)]))

    assert repository.physical_index == PHYSICAL


@respx.mock
def test_a_missing_alias_after_the_swap_is_transient() -> None:
    respx.put(f"{BASE}/rag-chunks-v2").mock(return_value=httpx.Response(200))
    respx.post(f"{BASE}/rag-chunks-v2/_bulk?refresh=false").mock(return_value=_bulk_response())
    respx.put(f"{BASE}/rag-chunks-v2/_settings").mock(return_value=httpx.Response(200))
    respx.post(ALIASES_URL).mock(return_value=httpx.Response(200))
    respx.get(f"{BASE}/_alias/{READ_ALIAS}").mock(return_value=httpx.Response(404))
    respx.get(f"{BASE}/_alias/{WRITE_ALIAS}").mock(
        return_value=httpx.Response(200, json={"rag-chunks-v2": {"aliases": {WRITE_ALIAS: {}}}})
    )

    with pytest.raises(TransientError):
        asyncio.run(_repository(httpx.AsyncClient()).rebuild_index(new_version=2, actions=[]))


def test_a_missing_opensearch_url_is_a_configuration_error() -> None:
    repository = OpenSearchRepository(_settings(opensearch_url=None))

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.ensure_index())

    assert caught.value.code is ErrorCode.CONFIGURATION
