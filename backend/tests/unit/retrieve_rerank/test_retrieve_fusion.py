from __future__ import annotations

import pytest
from retrieve_fakes import hit

from rag.retrieve_rerank.business.fusion import dense_only, fuse


def test_rrf_sums_the_rank_contributions_of_both_retrievers() -> None:
    bm25 = [hit("c1", "p1"), hit("c2", "p2")]
    dense = [hit("c1", "p1"), hit("c3", "p3")]

    fused = fuse(bm25, dense, query_entity_ids=[], entity_boost=0.01)

    scores = {item.chunk_id: item.score for item in fused}
    assert scores["c1"] == pytest.approx(2 / 61)
    assert scores["c2"] == pytest.approx(1 / 62)
    assert scores["c3"] == pytest.approx(1 / 62)
    assert fused[0].chunk_id == "c1"


def test_found_by_records_each_retriever_once() -> None:
    fused = fuse(
        [hit("c1", "p1")],
        [hit("c1", "p1")],
        query_entity_ids=[],
        entity_boost=0.01,
    )

    assert fused[0].found_by == ("bm25", "dense")


def test_the_entity_boost_adds_once_per_shared_entity() -> None:
    fused = fuse(
        [hit("c1", "p1", entity_ids=("e-1", "e-2"))],
        [],
        query_entity_ids=["e-1", "e-2", "e-3"],
        entity_boost=0.01,
    )

    assert fused[0].score == pytest.approx(1 / 61 + 0.02)


def test_ties_break_on_the_chunk_id() -> None:
    fused = fuse(
        [hit("c2", "p2")],
        [hit("c1", "p1")],
        query_entity_ids=[],
        entity_boost=0.0,
    )

    assert [item.chunk_id for item in fused] == ["c1", "c2"]


def test_dense_only_keeps_the_raw_scores_and_dense_order() -> None:
    dense = [
        hit("c1", "p1", score=0.4),
        hit("c2", "p2", score=0.9),
        hit("c3", "p1", score=0.7),
    ]

    ranked = dense_only(dense)

    assert [item.chunk_id for item in ranked] == ["c2", "c3", "c1"]
    assert ranked[0].score == 0.9
    assert ranked[0].found_by == ("dense",)
    assert ranked[0].parent_id == "p2"
