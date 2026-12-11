"""Rerank score handling: replace fused scores, sort, and the threshold gate.

The reranker scores the top-20 fused candidates. A successful score replaces
the fused score so the passage order and the audit's top-1/margin describe the
reranked list; a timeout keeps the fused order and is recorded as a fallback.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from rag.retrieve_rerank.business.models import FusedHit

RerankState = Literal["applied", "fallback", "none"]
MARGIN_REFERENCE_INDEX = 4


def with_rerank_scores(
    hits: Sequence[FusedHit],
    scores: Sequence[float],
) -> list[FusedHit]:
    scored = [
        FusedHit(
            chunk_id=hit.chunk_id,
            parent_id=hit.parent_id,
            doc_class=hit.doc_class,
            entity_ids=hit.entity_ids,
            score=max(0.0, float(scores[index])) if index < len(scores) else 0.0,
            found_by=hit.found_by,
            text=hit.text,
        )
        for index, hit in enumerate(hits)
    ]
    scored.sort(key=lambda item: (-item.score, item.chunk_id))
    return scored


def top1_and_margin(selected: Sequence[FusedHit]) -> tuple[float, float]:
    if not selected:
        return 0.0, 0.0
    reference = (
        selected[MARGIN_REFERENCE_INDEX].score
        if len(selected) > MARGIN_REFERENCE_INDEX
        else selected[-1].score
    )
    return selected[0].score, max(0.0, selected[0].score - reference)


def clears_thresholds(
    top1: float,
    margin: float,
    *,
    min_top_score: float,
    min_margin: float,
) -> bool:
    return top1 >= min_top_score and margin >= min_margin


__all__ = [
    "MARGIN_REFERENCE_INDEX",
    "RerankState",
    "clears_thresholds",
    "top1_and_margin",
    "with_rerank_scores",
]
