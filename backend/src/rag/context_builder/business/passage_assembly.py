"""Child and parent assembly with the entitlement re-check.

Each ranked passage resolves its child chunk (required) and its parent section
header (optional). A child from another tenant is a fail-closed error; a child
whose ACL groups do not intersect the caller's groups is dropped. Duplicate
chunks and duplicate parents are removed, keeping the higher-ranked passage.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.context_builder.business.models import ChunkItem, PassageCandidate
from rag.contracts.dtos import RankedPassage

DEFAULT_TITLE = "Document"


def assemble(
    ranked: Sequence[RankedPassage],
    items: Mapping[str, ChunkItem],
    *,
    tenant: str,
    acl_groups: frozenset[str],
) -> tuple[list[PassageCandidate], int]:
    candidates: list[PassageCandidate] = []
    seen_chunks: set[str] = set()
    seen_parents: set[str] = set()
    dropped = 0
    for passage in sorted(ranked, key=lambda item: item.rank):
        if passage.chunkId in seen_chunks or passage.parentId in seen_parents:
            continue
        child = items.get(passage.chunkId)
        if child is None:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "a retrieved chunk is missing from the chunk store",
            )
        if child.tenant != tenant:
            raise PermanentError(
                ErrorCode.FORBIDDEN,
                "a retrieved chunk does not belong to the tenant",
            )
        if not child.acl_groups or not set(child.acl_groups).intersection(acl_groups):
            dropped += 1
            continue
        if not child.text.strip():
            dropped += 1
            continue
        parent = items.get(passage.parentId)
        section_path = (
            parent.section_path
            if parent is not None and parent.tenant == tenant
            else child.section_path
        )
        page_start = max(1, child.page_start)
        page_end = max(page_start, child.page_end)
        candidates.append(
            PassageCandidate(
                chunk_id=child.chunk_id,
                parent_id=passage.parentId,
                title=_title(section_path),
                page_start=page_start,
                page_end=page_end,
                text=child.text,
                rank=passage.rank,
                doc_class=child.doc_class,
            )
        )
        seen_chunks.add(passage.chunkId)
        seen_parents.add(passage.parentId)
    return candidates, dropped


def _title(section_path: Sequence[str]) -> str:
    for part in reversed(section_path):
        cleaned = str(part).strip()
        if cleaned:
            return cleaned[:512]
    return DEFAULT_TITLE
