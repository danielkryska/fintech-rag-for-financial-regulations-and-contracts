from __future__ import annotations

import asyncio
from typing import Any

import pytest

from rag.commons.errors import ErrorCode, TransientError
from rag.index_writer.rebuild import rebuild_index
from rag.index_writer.repositories.opensearch import RebuildResult


class FakeChunks:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items

    async def iter_children(self):
        for item in self.items:
            yield item


class FakeCache:
    def __init__(self, vectors: dict[str, tuple[float, ...]]) -> None:
        self.vectors = vectors
        self.gets: list[tuple[str, str]] = []

    async def get(self, embedding_model: str, content_hash: str) -> tuple[float, ...] | None:
        self.gets.append((embedding_model, content_hash))
        return self.vectors.get(f"EMB#{embedding_model}#{content_hash}")


class FakeIndex:
    def __init__(self) -> None:
        self.calls: list[tuple[int, list[Any]]] = []

    async def rebuild_index(self, *, new_version: int, actions: list[Any]) -> RebuildResult:
        self.calls.append((new_version, list(actions)))
        return RebuildResult(old_index="rag-chunks-v1", new_index="rag-chunks-v2", keep_days=7)


def _stored_item(content_hash: str = "a" * 64) -> dict[str, Any]:
    return {
        "chunkId": "0123456789abcdef",
        "docId": "doc-1",
        "docVersion": 1,
        "tenant": "acme",
        "aclGroups": ["/acme/geneva"],
        "docClass": "regulated",
        "sectionPath": ["1 Introduction"],
        "parentId": "parent",
        "pageStart": 1,
        "pageEnd": 2,
        "entityIds": ["entity-1"],
        "contentHash": content_hash,
        "text": "redacted chunk text",
    }


def test_the_runbook_streams_children_through_the_cache() -> None:
    cache = FakeCache({"EMB#bge-m3#" + "a" * 64: (0.5,) * 1024})
    index = FakeIndex()

    result = asyncio.run(
        rebuild_index(
            chunks=FakeChunks([_stored_item()]),
            cache=cache,
            opensearch=index,
            new_version=2,
            embedding_model="bge-m3",
        )
    )

    assert result.new_index == "rag-chunks-v2"
    assert cache.gets == [("bge-m3", "a" * 64)]
    number, actions = index.calls[0]
    assert number == 2
    document = actions[0].document
    assert actions[0].chunk_id == "0123456789abcdef"
    assert document["text"] == "redacted chunk text"
    assert document["embeddingModel"] == "bge-m3"
    assert document["aclGroups"] == ["/acme/geneva"]
    assert len(document["embedding"]) == 1024


def test_a_missing_cached_vector_stops_the_rebuild() -> None:
    with pytest.raises(TransientError) as caught:
        asyncio.run(
            rebuild_index(
                chunks=FakeChunks([_stored_item()]),
                cache=FakeCache({}),
                opensearch=FakeIndex(),
                new_version=2,
                embedding_model="bge-m3",
            )
        )

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE
