"""Prompt token budget: system, question/context, and the passage remainder.

The allocation follows the chunk: ``PROMPT_BUDGET_TOKENS`` (6,000 by default)
with 600 reserved for the system instructions and 600 for the question, leaving
the rest for passages. A question that overruns its allocation reduces the
passage budget; it is never truncated. Passages are added in rank order and the
lower-ranked remainder is dropped once the budget is exhausted.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rag.context_builder.business.models import PassageCandidate

TokenCounter = Callable[[str], int]

SYSTEM_BUDGET_TOKENS = 600
QUESTION_BUDGET_TOKENS = 600
WRAPPER_OVERHEAD_TOKENS = 32
PASSAGE_OVERHEAD_TOKENS = 8
DEFAULT_TOTAL_BUDGET = 6_000


@dataclass(frozen=True, slots=True)
class BudgetResult:
    passages: tuple[PassageCandidate, ...]
    passage_tokens: int
    question_tokens: int
    dropped: int


def fit_passages(
    question: str,
    candidates: Sequence[PassageCandidate],
    *,
    count_tokens: TokenCounter,
    total_budget: int = DEFAULT_TOTAL_BUDGET,
) -> BudgetResult:
    question_tokens = count_tokens(question)
    question_extra = max(0, question_tokens - QUESTION_BUDGET_TOKENS)
    available = (
        total_budget
        - SYSTEM_BUDGET_TOKENS
        - QUESTION_BUDGET_TOKENS
        - WRAPPER_OVERHEAD_TOKENS
        - question_extra
    )
    if available <= 0:
        return BudgetResult((), 0, question_tokens, len(candidates))
    selected: list[PassageCandidate] = []
    used = 0
    for candidate in candidates:
        cost = (
            count_tokens(candidate.text) + count_tokens(candidate.title) + PASSAGE_OVERHEAD_TOKENS
        )
        if used + cost > available:
            break
        selected.append(candidate)
        used += cost
    return BudgetResult(tuple(selected), used, question_tokens, len(candidates) - len(selected))
