"""Top-20 candidates, the best chunk per parent section, then RETRIEVE_TOP_N."""

from __future__ import annotations

from collections.abc import Sequence

from rag.retrieve_rerank.business.models import FusedHit

CANDIDATE_LIMIT = 20


def select(fused: Sequence[FusedHit], *, top_n: int) -> list[FusedHit]:
    candidates = list(fused[:CANDIDATE_LIMIT])
    best_by_parent: dict[str, FusedHit] = {}
    for hit in candidates:
        current = best_by_parent.get(hit.parent_id)
        if current is None or hit.score > current.score:
            best_by_parent[hit.parent_id] = hit
    selected = sorted(best_by_parent.values(), key=lambda item: (-item.score, item.chunk_id))
    return selected[:top_n]
