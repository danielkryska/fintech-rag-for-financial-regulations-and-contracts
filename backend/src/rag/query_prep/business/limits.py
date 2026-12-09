"""Deterministic intake limits and business-refusal reasons.

These checks are cheap and run before any detection work. A refusal is a normal
business outcome (a ``denied`` PreparedQueryMessage), not an error: the message
is acknowledged and downstream retrieval is skipped.
"""

from __future__ import annotations

from dataclasses import dataclass

from rag.contracts.dtos import QueryMessage

MAX_QUESTION_CHARS = 2_000
MAX_CHAT_TURNS = 6
MAX_TOTAL_CHARS = 12_000
MAX_QUESTION_MARKS = 3

ENTITLEMENT_DENIED = "ENTITLEMENT_DENIED"
CONTEXT_TOO_LARGE = "CONTEXT_TOO_LARGE"
INJECTION_BLOCKED = "INJECTION_BLOCKED"
OUT_OF_SCOPE = "OUT_OF_SCOPE"
TOO_COMPLEX = "TOO_COMPLEX"

HINTS: dict[str, str] = {
    ENTITLEMENT_DENIED: "Tenant or scope not allowed for chat.",
    CONTEXT_TOO_LARGE: "Question or history is over the limit.",
    INJECTION_BLOCKED: "Remove the instruction and ask again.",
    OUT_OF_SCOPE: "The question is outside the knowledge scope.",
    TOO_COMPLEX: "Split the question into smaller ones.",
}


@dataclass(frozen=True, slots=True)
class Denial:
    reason_code: str
    hint: str


def denial(reason_code: str) -> Denial:
    return Denial(reason_code=reason_code, hint=HINTS[reason_code])


def check_entitlements(job: QueryMessage) -> Denial | None:
    if not job.entitlements.groups:
        return denial(ENTITLEMENT_DENIED)
    return None


def check_hard_limits(job: QueryMessage) -> Denial | None:
    if not 1 <= len(job.question) <= MAX_QUESTION_CHARS:
        return denial(CONTEXT_TOO_LARGE)
    if len(job.chatContext) > MAX_CHAT_TURNS:
        return denial(CONTEXT_TOO_LARGE)
    total = len(job.question) + sum(len(turn.text) for turn in job.chatContext)
    if total > MAX_TOTAL_CHARS:
        return denial(CONTEXT_TOO_LARGE)
    return None


def check_complexity(question: str) -> Denial | None:
    if not any(char.isalnum() for char in question):
        return denial(OUT_OF_SCOPE)
    if question.count("?") > MAX_QUESTION_MARKS:
        return denial(TOO_COMPLEX)
    return None
