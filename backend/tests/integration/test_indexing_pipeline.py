"""C4 embed-and-index pipeline against the live local stack.

Uploads the golden synthetic PDF through the C2/C3 pipeline, lets the indexing
coordinator, embedding worker, and index writer run, and then queries the same
OpenSearch index by BM25 and by dense k-NN under the document's ACL and under a
non-entitled group. A second upload of the same bytes proves the content-hash
cache absorbs every chunk. Every created document is archived in ``finally``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from local_stack import Stack, load_env_file

from rag.contracts.dtos import DocumentStatus
from rag.embedding_worker.repositories.model_adapter import OllamaBgeM3Adapter
from rag.file_service.repositories.documents import DocumentsRepository

pytestmark = pytest.mark.integration

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "manual" / "pdfs"
GOLDEN_PDF = FIXTURE_DIR / "m7-c4-multisection.pdf"
TENANT = "acme"
GENEVA = "/acme/geneva"
ZURICH = "/acme/zurich"
EMBEDDING_DIMENSIONS = 1024
CACHE_VECTOR_BYTES = EMBEDDING_DIMENSIONS * 4
INDEXED_TIMEOUT_SECONDS = 180.0
EMBEDDING_LOG_TIMEOUT_SECONDS = 30.0
QUERY_K = 50

_RUN_FIELDS = re.compile(r"chunks=(\d+) cache_hits=(\d+) cache_misses=(\d+) model_calls=(\d+)")
_BM25_PHRASES = (
    "Geneva custody ledger",
    "Zurich retention schedule",
    "Custody Identity Record",
    "seven years before archival",
)


def _upload(stack: Stack, filename: str) -> tuple[str, int]:
    data = GOLDEN_PDF.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    created = stack.request(
        "POST",
        "/documents",
        user="rita",
        json={
            "filename": filename,
            "sizeBytes": len(data),
            "sha256": sha256,
            "mime": "application/pdf",
            "aclGroups": [GENEVA],
            "docClass": "general",
        },
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    upload = httpx.put(
        payload["uploadUrl"],
        content=data,
        headers={"Content-Type": "application/pdf", "x-amz-meta-sha256": sha256},
        timeout=30.0,
    )
    assert upload.status_code == 200, upload.text
    return str(payload["docId"]), int(payload["version"])


def _archive(stack: Stack, doc_id: str) -> None:
    stack.request(
        "DELETE",
        f"/documents/{doc_id}",
        user="rita",
        json={"reasonCode": "TEST_CLEANUP"},
    )


def _force_archive(stack: Stack, doc_id: str) -> None:
    # The ACL test leaves the document under Zurich, which rita cannot archive
    # through the API, so clean up through the repository.
    async def run() -> None:
        repository = DocumentsRepository(stack.aws, stack.settings.documents_table)
        record = await repository.get_latest(doc_id)
        if record is not None and not record.archived:
            await repository.mark_archived(record, archived_at=datetime.now(UTC))

    asyncio.run(run())


def _manifest(stack: Stack, doc_id: str, version: int) -> dict[str, Any]:
    key = f"processed/{TENANT}/{doc_id}/v{version}/manifest.json"
    return json.loads(stack.read_object(stack.settings.processed_bucket, key))


def _split(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    children = [item for item in items if not item.get("isParent")]
    parents = [item for item in items if item.get("isParent")]
    return children, parents


def _assert_children(children: list[dict[str, Any]]) -> None:
    assert children
    for child in children:
        assert child["isParent"] is False
        assert child["chunkId"]
        assert child["text"].strip()
        assert child["tenant"] == TENANT
        assert child["aclGroups"] == [GENEVA]
        assert child["docClass"] == "general"
        assert isinstance(child["sectionPath"], list)
        assert isinstance(child["entityIds"], list)
        assert child["contentHash"]
        assert "parentId" in child
        assert "vector" not in child


def _assert_parents(parents: list[dict[str, Any]]) -> None:
    assert parents
    for parent in parents:
        assert parent["isParent"] is True
        assert parent["text"].strip()
        assert parent["tenant"] == TENANT
        assert "contentHash" not in parent
        assert "vector" not in parent


def _assert_cache(stack: Stack, children: list[dict[str, Any]]) -> None:
    model = stack.settings.embedding_model
    for child in children:
        content_hash = child["contentHash"]
        item = stack.cache_item(model, content_hash)
        assert item is not None, f"missing cache item for {content_hash}"
        assert item["PK"] == f"EMB#{model}#{content_hash}"
        assert item["embeddingModel"] == model
        assert item["contentHash"] == content_hash
        assert int(item["dimensions"]) == EMBEDDING_DIMENSIONS
        assert len(item["vector"]) == CACHE_VECTOR_BYTES


def _assert_index_state(stack: Stack, doc_id: str, children: list[dict[str, Any]]) -> None:
    alias = stack.settings.chunks_index_alias
    write_alias = stack.settings.chunks_index_write_alias
    physical = f"{alias}-v{stack.settings.chunks_index_version}"

    aliases = stack.opensearch_request("GET", f"/_alias/{alias}")
    assert aliases.status_code == 200, aliases.text
    assert physical in aliases.json(), aliases.json()
    assert alias in aliases.json()[physical]["aliases"]

    write = stack.opensearch_request("GET", f"/_alias/{write_alias}")
    assert write.status_code == 200, write.text
    assert physical in write.json(), write.json()
    assert write.json()[physical]["aliases"][write_alias]["is_write_index"] is True

    mapping_response = stack.opensearch_request("GET", f"/{physical}/_mapping")
    assert mapping_response.status_code == 200, mapping_response.text
    mappings = next(iter(mapping_response.json().values()))["mappings"]
    assert mappings["dynamic"] == "strict"
    properties = mappings["properties"]
    embedding = properties["embedding"]
    assert embedding["type"] == "knn_vector"
    assert embedding["dimension"] == EMBEDDING_DIMENSIONS
    method = embedding["method"]
    assert method["name"] == "hnsw"
    assert method["engine"] == "lucene"
    assert properties["text"]["analyzer"] == "rag_english"

    count = stack.opensearch_request(
        "POST",
        f"/{alias}/_search",
        json={"size": 0, "query": {"term": {"docId": doc_id}}},
    )
    assert count.status_code == 200, count.text
    assert count.json()["hits"]["total"]["value"] == len(children)

    chunk_id = children[0]["chunkId"]
    document = stack.opensearch_request("GET", f"/{alias}/_doc/{chunk_id}")
    assert document.status_code == 200, document.text
    source = document.json()
    assert source["_id"] == chunk_id
    assert len(source["_source"]["embedding"]) == EMBEDDING_DIMENSIONS
    assert source["_source"]["contentHash"] == children[0]["contentHash"]


def _acl_clauses(
    groups: tuple[str, ...],
    *,
    doc_id: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[dict[str, Any]] = [
        {"term": {"tenant": TENANT}},
        {"terms": {"aclGroups": list(groups)}},
    ]
    if doc_id is not None:
        clauses.append({"term": {"docId": doc_id}})
    return clauses


def _bm25_hits(
    stack: Stack,
    phrase: str,
    groups: tuple[str, ...],
    *,
    doc_id: str | None = None,
    size: int = QUERY_K,
) -> list[str]:
    body = {
        "size": size,
        "query": {
            "bool": {
                "must": [{"match": {"text": phrase}}],
                "filter": _acl_clauses(groups, doc_id=doc_id),
            }
        },
    }
    response = stack.opensearch_request(
        "POST",
        f"/{stack.settings.chunks_index_alias}/_search",
        json=body,
    )
    assert response.status_code == 200, response.text
    return [hit["_id"] for hit in response.json()["hits"]["hits"]]


def _knn_hits(
    stack: Stack,
    vector: tuple[float, ...],
    groups: tuple[str, ...],
    *,
    doc_id: str | None = None,
    k: int = QUERY_K,
) -> list[str]:
    body = {
        "size": k,
        "query": {
            "knn": {
                "embedding": {
                    "vector": list(vector),
                    "k": k,
                    "filter": {"bool": {"filter": _acl_clauses(groups, doc_id=doc_id)}},
                }
            }
        },
    }
    response = stack.opensearch_request(
        "POST",
        f"/{stack.settings.chunks_index_alias}/_search",
        json=body,
    )
    assert response.status_code == 200, response.text
    return [hit["_id"] for hit in response.json()["hits"]["hits"]]


def _embed_query(stack: Stack, text: str) -> tuple[float, ...]:
    adapter = OllamaBgeM3Adapter(
        stack.settings.embedding_model,
        base_url=stack.settings.embedding_base_url,
        api_key=None,
        timeout_seconds=60.0,
    )
    batch = asyncio.run(adapter.embed([text]))
    assert len(batch.vectors) == 1
    vector = batch.vectors[0]
    assert len(vector) == EMBEDDING_DIMENSIONS
    return vector


def _expected_chunk(children: list[dict[str, Any]]) -> tuple[str, str]:
    by_id = {child["chunkId"]: child["text"] for child in children}
    for phrase in _BM25_PHRASES:
        matches = [chunk_id for chunk_id, text in by_id.items() if phrase.lower() in text.lower()]
        if len(matches) == 1:
            return phrase, matches[0]
    chunk_id, text = next(iter(by_id.items()))
    words = re.findall(r"[A-Za-z]{4,}", re.sub(r"<[^>]+>", " ", text))
    assert words, "the golden PDF produced no searchable text"
    return " ".join(words[:3]), chunk_id


def _embedding_run(
    stack: Stack,
    doc_id: str,
    *,
    started_ms: int,
    timeout: float = EMBEDDING_LOG_TIMEOUT_SECONDS,
) -> dict[str, int]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        totals = {"chunks": 0, "cache_hits": 0, "cache_misses": 0, "model_calls": 0}
        found = False
        for event in stack.log_events(stack.embedding_log_group, start_ms=started_ms):
            message = str(event.get("message", ""))
            if doc_id not in message or "embedding_worker" not in message:
                continue
            match = _RUN_FIELDS.search(message)
            if not match:
                continue
            found = True
            chunks, hits, misses, calls = (int(value) for value in match.groups())
            totals["chunks"] += chunks
            totals["cache_hits"] += hits
            totals["cache_misses"] += misses
            totals["model_calls"] += calls
        if found:
            return totals
        time.sleep(1.0)
    raise AssertionError(f"no embedding run log for {doc_id} within {timeout:.0f}s")


@pytest.mark.smoke
def test_golden_pdf_reaches_indexed_and_is_searchable_by_bm25_and_knn(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    try:
        doc_id, version = _upload(stack, f"c4-golden-{marker}.pdf")
        document = stack.wait_for_indexed(doc_id, version, timeout=INDEXED_TIMEOUT_SECONDS)
        assert document["status"] == "INDEXED"

        items = stack.chunk_items(doc_id, version)
        children, parents = _split(items)
        manifest = _manifest(stack, doc_id, version)
        assert manifest["chunkCount"] == len(children)
        assert len(children) >= 2, "the fixture must produce at least two sections"
        assert set(manifest["contentHashes"]) == {child["chunkId"] for child in children}
        assert set(manifest["aclGroups"]) == {GENEVA}
        assert any(child["entityIds"] for child in children)

        _assert_children(children)
        _assert_parents(parents)
        _assert_cache(stack, children)
        _assert_index_state(stack, doc_id, children)

        phrase, expected_chunk_id = _expected_chunk(children)
        bm25_hits = _bm25_hits(stack, phrase, (GENEVA,), doc_id=doc_id)
        assert bm25_hits[0] == expected_chunk_id, phrase

        vector = _embed_query(stack, phrase)
        knn_hits = _knn_hits(stack, vector, (GENEVA,), doc_id=doc_id)
        assert knn_hits[0] == expected_chunk_id, phrase

        assert _bm25_hits(stack, phrase, (ZURICH,), doc_id=doc_id) == []
        assert _knn_hits(stack, vector, (ZURICH,), doc_id=doc_id) == []
    finally:
        if doc_id is not None:
            _archive(stack, doc_id)


def test_reingesting_the_same_bytes_uses_the_embedding_cache(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    doc_ids: list[str] = []
    try:
        first_id, first_version = _upload(stack, f"c4-cache-first-{marker}.pdf")
        doc_ids.append(first_id)
        stack.wait_for_indexed(first_id, first_version, timeout=INDEXED_TIMEOUT_SECONDS)

        second_started_ms = int(time.time() * 1000) - 1000
        second_id, second_version = _upload(stack, f"c4-cache-second-{marker}.pdf")
        doc_ids.append(second_id)
        stack.wait_for_indexed(second_id, second_version, timeout=INDEXED_TIMEOUT_SECONDS)
        second_run = _embedding_run(stack, second_id, started_ms=second_started_ms)
        manifest = _manifest(stack, second_id, second_version)
        assert second_run["chunks"] == manifest["chunkCount"]
        assert second_run["cache_hits"] == manifest["chunkCount"]
        assert second_run["cache_misses"] == 0
        assert second_run["model_calls"] == 0
    finally:
        for doc_id in doc_ids:
            _archive(stack, doc_id)


def _keycloak_admin_token(stack: Stack) -> str:
    env = load_env_file()
    username = os.environ.get("KEYCLOAK_ADMIN") or env.get("KEYCLOAK_ADMIN")
    password = os.environ.get("KEYCLOAK_ADMIN_PASSWORD") or env.get("KEYCLOAK_ADMIN_PASSWORD")
    if not username or not password:
        raise AssertionError("Keycloak admin credentials are not configured")
    response = httpx.post(
        f"{stack.keycloak_url}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": username,
            "password": password,
        },
        timeout=30.0,
    )
    response.raise_for_status()
    token = response.json().get("access_token")
    assert isinstance(token, str) and token
    return token


def _admin_get(stack: Stack, token: str, path: str, **params: str) -> Any:
    response = httpx.get(
        f"{stack.keycloak_url}/admin/realms/{stack.realm}{path}",
        headers={"Authorization": f"Bearer {token}"},
        params=params,
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()


def _find_group_id(stack: Stack, token: str, path: str) -> str | None:
    return _search_groups(stack, token, _admin_get(stack, token, "/groups"), path)


def _search_groups(
    stack: Stack,
    token: str,
    groups: list[dict[str, Any]],
    path: str,
) -> str | None:
    for group in groups:
        if group.get("path") == path:
            return str(group["id"])
        if int(group.get("subGroupCount") or 0) > 0:
            children = _admin_get(stack, token, f"/groups/{group['id']}/children")
            found = _search_groups(stack, token, children, path)
            if found is not None:
                return found
    return None


def _set_zurich_membership(stack: Stack, *, add: bool) -> None:
    token = _keycloak_admin_token(stack)
    user = _admin_get(stack, token, "/users", username="rita", exact="true")
    assert user, "the rita directory user is missing"
    group = _find_group_id(stack, token, ZURICH)
    assert group is not None, "the Zurich group is missing"
    url = f"{stack.keycloak_url}/admin/realms/{stack.realm}/users/{user[0]['id']}/groups/{group}"
    response = httpx.request(
        "PUT" if add else "DELETE",
        url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    )
    response.raise_for_status()


def _patch_acl_until_accepted(
    stack: Stack,
    doc_id: str,
    acl_groups: list[str],
    *,
    timeout: float = 70.0,
) -> httpx.Response:
    # The file service caches directory entitlements for 60 seconds, so a group
    # added through the admin API can take one cache lifetime to reach the API.
    deadline = time.monotonic() + timeout
    last: httpx.Response | None = None
    while time.monotonic() < deadline:
        last = stack.request(
            "PATCH",
            f"/documents/{doc_id}",
            user="rita",
            json={"aclGroups": acl_groups},
        )
        if last.status_code == 200:
            return last
        if last.status_code != 403:
            break
        time.sleep(2.0)
    raise AssertionError(
        f"the ACL PATCH was not accepted; status={None if last is None else last.status_code}"
    )


def test_an_acl_change_reindexes_an_indexed_document(stack: Stack) -> None:
    marker = uuid4().hex[:12]
    doc_id: str | None = None
    _set_zurich_membership(stack, add=True)
    try:
        doc_id, version = _upload(stack, f"c4-reindex-{marker}.pdf")
        stack.wait_for_indexed(doc_id, version, timeout=INDEXED_TIMEOUT_SECONDS)

        children, _ = _split(stack.chunk_items(doc_id, version))
        phrase, expected_chunk_id = _expected_chunk(children)
        vector = _embed_query(stack, phrase)
        assert _bm25_hits(stack, phrase, (GENEVA,), doc_id=doc_id)[0] == expected_chunk_id
        assert _knn_hits(stack, vector, (GENEVA,), doc_id=doc_id)[0] == expected_chunk_id

        patched = _patch_acl_until_accepted(stack, doc_id, [ZURICH])
        assert patched.json()["aclGroups"] == [ZURICH]
        document = stack.wait_for_indexed(doc_id, version, timeout=INDEXED_TIMEOUT_SECONDS)
        assert document["aclGroups"] == [ZURICH]
        assert document["status"] == DocumentStatus.INDEXED.value
        assert document.get("reindexPending") is False

        refreshed, _ = _split(stack.chunk_items(doc_id, version))
        assert refreshed
        assert all(child["aclGroups"] == [ZURICH] for child in refreshed)
        _assert_index_state(stack, doc_id, refreshed)

        assert _bm25_hits(stack, phrase, (GENEVA,), doc_id=doc_id) == []
        assert _knn_hits(stack, vector, (GENEVA,), doc_id=doc_id) == []
        assert _bm25_hits(stack, phrase, (ZURICH,), doc_id=doc_id)[0] == expected_chunk_id
        assert _knn_hits(stack, vector, (ZURICH,), doc_id=doc_id)[0] == expected_chunk_id
    finally:
        if doc_id is not None:
            _force_archive(stack, doc_id)
        _set_zurich_membership(stack, add=False)
