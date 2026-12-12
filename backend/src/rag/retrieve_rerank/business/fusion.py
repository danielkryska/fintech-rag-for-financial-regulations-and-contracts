"""Reciprocal-rank fusion plus the entity boost.

Each retriever contributes ``1 / (k + rank)`` for a chunk (k = 60); a chunk
present in both lists keeps the sum. Every entity id shared with the query adds
``ENTITY_BOOST``. Ties break on the chunk id so the result is deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence

from rag.retrieve_rerank.business.models import FusedHit, SearchHit

RRF_K = 60


def fuse(
    bm25_hits: Sequence[SearchHit],
    dense_hits: Sequence[SearchHit],
    *,
    query_entity_ids: Sequence[str],
    entity_boost: float,
    rrf_k: int = RRF_K,
) -> list[FusedHit]:
    scores: dict[str, float] = {}
    first_hit: dict[str, SearchHit] = {}
    found_by: dict[str, set[str]] = {}
    for source, hits in (("bm25", bm25_hits), ("dense", dense_hits)):
        for rank, hit in enumerate(hits, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
            first_hit.setdefault(hit.chunk_id, hit)
            found_by.setdefault(hit.chunk_id, set()).add(source)

    wanted = set(query_entity_ids)
    fused: list[FusedHit] = []
    for chunk_id, score in scores.items():
        hit = first_hit[chunk_id]
        shared = len(set(hit.entity_ids) & wanted)
        fused.append(
            FusedHit(
                chunk_id=hit.chunk_id,
                parent_id=hit.parent_id,
                doc_class=hit.doc_class,
                entity_ids=hit.entity_ids,
                score=score + shared * entity_boost,
                found_by=tuple(sorted(found_by[chunk_id])),
                text=hit.text,
            )
        )
    fused.sort(key=lambda item: (-item.score, item.chunk_id))
    return fused


def dense_only(dense_hits: Sequence[SearchHit]) -> list[FusedHit]:
    ordered = sorted(dense_hits, key=lambda hit: (-hit.score, hit.chunk_id))
    return [
        FusedHit(
            chunk_id=hit.chunk_id,
            parent_id=hit.parent_id,
            doc_class=hit.doc_class,
            entity_ids=hit.entity_ids,
            score=hit.score,
            found_by=("dense",),
            text=hit.text,
        )
        for hit in ordered
    ]
