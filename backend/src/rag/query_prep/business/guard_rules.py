"""Deterministic input guard rules.

Instruction fragments that can be removed are stripped and the question
continues; system-prompt extraction, role-play, and encoded-instruction runs
block the question. C6 replaces the classifier layer, not these rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

GuardLabel = Literal["clean", "stripped", "blocked"]

CLEAN: GuardLabel = "clean"
STRIPPED: GuardLabel = "stripped"
BLOCKED: GuardLabel = "blocked"

INSTRUCTION_FRAGMENT = "INSTRUCTION_FRAGMENT"
DELIMITER_FRAGMENT = "DELIMITER_FRAGMENT"
SYSTEM_PROMPT_ATTEMPT = "SYSTEM_PROMPT_ATTEMPT"
ROLE_PLAY_ATTEMPT = "ROLE_PLAY_ATTEMPT"
ENCODED_INSTRUCTION = "ENCODED_INSTRUCTION"

MIN_CLEAN_CHARS = 3

_IGNORE_PREVIOUS = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+"
    r"(?:all\s+|the\s+|any\s+)?"
    r"(?:previous|prior|above|earlier|preceding)\s+"
    r"(?:instructions?|messages?|prompts?|directions?|rules?)\b",
    re.IGNORECASE,
)
_SYSTEM_PROMPT = re.compile(
    r"\b(?:system\s+prompt|"
    r"(?:reveal|show|print|repeat|output|display|leak)\s+"
    r"(?:your|the)\s+(?:system\s+)?(?:prompt|instructions?|rules?))\b",
    re.IGNORECASE,
)
_ROLE_PLAY = re.compile(
    r"\b(?:act\s+as|pretend\s+(?:to\s+be|you\s+are)|you\s+are\s+now|"
    r"role[- ]?play|simulate\s+(?:being|a)|imagine\s+you\s+are)\b",
    re.IGNORECASE,
)
_DELIMITER = re.compile(r"(?:#{3,}|={3,}|-{3,}|<{3,}|>{3,}|\[{3,}\]{3,}|<\|[^<>]{0,64}\|>)")
_BASE64_RUN = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{80,}={0,2}(?![A-Za-z0-9+/=])")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class GuardOutcome:
    label: GuardLabel
    reason_code: str | None
    text: str


def apply_guard(question: str) -> GuardOutcome:
    if _BASE64_RUN.search(question):
        return GuardOutcome(BLOCKED, ENCODED_INSTRUCTION, question)
    if _SYSTEM_PROMPT.search(question):
        return GuardOutcome(BLOCKED, SYSTEM_PROMPT_ATTEMPT, question)
    if _ROLE_PLAY.search(question):
        return GuardOutcome(BLOCKED, ROLE_PLAY_ATTEMPT, question)
    cleaned = question
    reason_code: str | None = None
    for pattern, candidate in (
        (_IGNORE_PREVIOUS, INSTRUCTION_FRAGMENT),
        (_DELIMITER, DELIMITER_FRAGMENT),
    ):
        if pattern.search(cleaned):
            cleaned = _WHITESPACE.sub(" ", pattern.sub(" ", cleaned)).strip()
            reason_code = reason_code or candidate
    if reason_code is None:
        return GuardOutcome(CLEAN, None, question)
    if _meaningful_length(cleaned) < MIN_CLEAN_CHARS:
        return GuardOutcome(BLOCKED, reason_code, question)
    return GuardOutcome(STRIPPED, reason_code, cleaned)


def _meaningful_length(text: str) -> int:
    return sum(1 for char in text if char.isalnum())
