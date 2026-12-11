"""The only placeholder keys the generated answer may contain."""

from __future__ import annotations

import re
from collections.abc import Sequence

from rag.contracts.dtos import PromptPassage

_PLACEHOLDER = re.compile(r"<[A-Za-z]+_(?:t)?[0-9]+>")


def collect_keys(question: str, passages: Sequence[PromptPassage]) -> list[str]:
    keys: set[str] = set()
    for text in (question, *(passage.text for passage in passages)):
        keys.update(match.group(0) for match in _PLACEHOLDER.finditer(text))
    return sorted(keys)
