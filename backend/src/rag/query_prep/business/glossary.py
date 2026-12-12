"""Acronym detection and expansion against the static glossary.

Finding candidates and expanding them are pure functions; the repository only
supplies the entries for the candidate acronyms.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]{1,11}")
_MIN_UPPERCASE = 2


@dataclass(frozen=True, slots=True)
class GlossarySnapshot:
    version: int
    entries: Mapping[str, str]

    @property
    def expanded(self) -> int:
        return len(self.entries)


GlossaryLoader = Callable[[tuple[str, ...]], Awaitable[GlossarySnapshot]]


def acronym_candidates(text: str) -> tuple[str, ...]:
    candidates: list[str] = []
    seen: set[str] = set()
    for token in _TOKEN.findall(text):
        if sum(character.isupper() for character in token) < _MIN_UPPERCASE:
            continue
        acronym = token.upper()
        if acronym in seen:
            continue
        seen.add(acronym)
        candidates.append(acronym)
    return tuple(candidates)


def expand_embedding_text(text: str, entries: Mapping[str, str]) -> str:
    for acronym in sorted(entries, key=lambda item: (-len(item), item)):
        text = _expand_with(text, acronym, entries[acronym])
    return text


def _expand_with(text: str, acronym: str, definition: str) -> str:
    replacement = f"{acronym} ({definition})"

    def _replace(_match: re.Match[str]) -> str:
        return replacement

    return _acronym_pattern(acronym).sub(_replace, text)


def _acronym_pattern(acronym: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?<![A-Za-z0-9]){re.escape(acronym)}(?![A-Za-z0-9])(?![ \t]*\()",
        re.IGNORECASE,
    )


__all__ = ["GlossaryLoader", "GlossarySnapshot", "acronym_candidates", "expand_embedding_text"]
