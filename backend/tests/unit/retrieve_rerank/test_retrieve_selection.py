from __future__ import annotations

from rag.retrieve_rerank.business.models import FusedHit
from rag.retrieve_rerank.business.selection import CANDIDATE_LIMIT, select


def _fused(chunk_id: str, parent_id: str, score: float) -> FusedHit:
    return FusedHit(
        chunk_id=chunk_id,
        parent_id=parent_id,
        doc_class="general",
        entity_ids=(),
        score=score,
        found_by=("bm25",),
    )


def test_only_the_top_twenty_candidates_are_considered() -> None:
    fused = [_fused(f"c{index:02d}", f"p{index:02d}", 100.0 - index) for index in range(25)]

    selected = select(fused, top_n=CANDIDATE_LIMIT)

    assert len(selected) == CANDIDATE_LIMIT
    assert selected[-1].parent_id == "p19"


def test_the_best_chunk_per_parent_is_kept() -> None:
    fused = [
        _fused("c1", "p1", 0.5),
        _fused("c2", "p2", 0.4),
        _fused("c3", "p1", 0.9),
    ]

    selected = select(fused, top_n=5)

    assert [item.chunk_id for item in selected] == ["c3", "c2"]


def test_the_selection_is_cut_at_top_n() -> None:
    fused = [
        _fused("c1", "p1", 0.9),
        _fused("c2", "p2", 0.8),
        _fused("c3", "p3", 0.7),
    ]

    selected = select(fused, top_n=2)

    assert [item.chunk_id for item in selected] == ["c1", "c2"]


def test_equal_scores_keep_the_first_chunk_of_a_parent() -> None:
    fused = [
        _fused("c1", "p1", 0.5),
        _fused("c2", "p1", 0.5),
    ]

    selected = select(fused, top_n=5)

    assert [item.chunk_id for item in selected] == ["c1"]
