"""Deterministic follow-up resolution against the in-memory chat context.

A short question that leans on a reference ("it", "they", "the same one") or a
follow-up opener ("and what about") is made standalone by prefixing the most
recent prior user turn. No model call; the chat context is already redacted.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from rag.contracts.dtos import ChatTurn

MAX_FOLLOWUP_QUESTION_CHARS = 160
MAX_STANDALONE_CHARS = 2_000

_FOLLOWUP_OPENER = re.compile(
    r"^\s*(?:and\b|also\b|what about\b|how about\b|and also\b|"
    r"what if\b|then\b)",
    re.IGNORECASE,
)
_REFERENCE = re.compile(
    r"\b(?:it|its|they|them|their|this|that|these|those|he|she|him|her|"
    r"the former|the latter|the same|"
    r"the (?:first|second|third|previous|last) one)\b",
    re.IGNORECASE,
)


def resolve_followup(question: str, chat_context: Sequence[ChatTurn]) -> tuple[str, bool]:
    if not chat_context or len(question) > MAX_FOLLOWUP_QUESTION_CHARS:
        return question, False
    if not _FOLLOWUP_OPENER.search(question) and not _REFERENCE.search(question):
        return question, False
    prior = _last_user_turn(chat_context)
    if prior is None:
        return question, False
    prefix = prior.text.strip()[: MAX_STANDALONE_CHARS - len(question) - 1].rstrip()
    if not prefix:
        return question, False
    return f"{prefix} {question}", True


def _last_user_turn(chat_context: Sequence[ChatTurn]) -> ChatTurn | None:
    for turn in reversed(chat_context):
        if turn.role == "user":
            return turn
    return None
