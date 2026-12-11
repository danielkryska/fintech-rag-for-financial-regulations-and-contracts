from __future__ import annotations

from collections.abc import Sequence

from rag.contracts.dtos import PromptPassage


def build_citation_map(passages: Sequence[PromptPassage]) -> dict[str, str]:
    return {str(passage.n): passage.chunkId for passage in passages}
