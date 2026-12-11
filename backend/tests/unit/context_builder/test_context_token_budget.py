from __future__ import annotations

from context_fakes import WordCounter

from rag.context_builder.business.models import PassageCandidate
from rag.context_builder.business.token_budget import (
    QUESTION_BUDGET_TOKENS,
    SYSTEM_BUDGET_TOKENS,
    WRAPPER_OVERHEAD_TOKENS,
    fit_passages,
)


def _candidate(text: str = "the supplier is liable", title: str = "Liability") -> PassageCandidate:
    return PassageCandidate(
        chunk_id="0000000000000001",
        parent_id="000000000000000a",
        title=title,
        page_start=1,
        page_end=1,
        text=text,
        rank=1,
    )


def test_the_fixed_allocation_leaves_only_the_remainder_for_passages() -> None:
    result = fit_passages(
        "q",
        [_candidate()],
        count_tokens=WordCounter(),
        total_budget=SYSTEM_BUDGET_TOKENS + QUESTION_BUDGET_TOKENS + WRAPPER_OVERHEAD_TOKENS + 10,
    )

    assert result.passages == ()
    assert result.dropped == 1


def test_passages_are_added_in_order_and_the_rest_are_dropped() -> None:
    candidates = [_candidate("one two three"), _candidate("four five six")]

    result = fit_passages(
        "q",
        candidates,
        count_tokens=WordCounter(),
        total_budget=1250,
    )

    assert len(result.passages) == 1
    assert result.dropped == 1


def test_a_question_over_its_allocation_reduces_the_passage_budget() -> None:
    question = "word " * (QUESTION_BUDGET_TOKENS + 100)
    candidates = [_candidate(f"passage {index}") for index in range(1, 6)]

    result = fit_passages(
        question,
        candidates,
        count_tokens=WordCounter(),
        total_budget=1370,
    )

    assert len(result.passages) == 3
    assert result.question_tokens == QUESTION_BUDGET_TOKENS + 100


def test_no_candidates_means_no_passages() -> None:
    result = fit_passages("q", [], count_tokens=WordCounter(), total_budget=6000)

    assert result.passages == ()
    assert result.dropped == 0


def test_a_budget_smaller_than_the_allocation_returns_nothing() -> None:
    result = fit_passages(
        "q",
        [_candidate()],
        count_tokens=WordCounter(),
        total_budget=100,
    )

    assert result.passages == ()
