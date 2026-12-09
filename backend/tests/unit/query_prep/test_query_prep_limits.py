from __future__ import annotations

from query_prep_fakes import make_entitlements, make_query_message

from rag.contracts.dtos import ChatTurn, QueryMessage
from rag.query_prep.business.limits import (
    CONTEXT_TOO_LARGE,
    ENTITLEMENT_DENIED,
    OUT_OF_SCOPE,
    TOO_COMPLEX,
    check_complexity,
    check_entitlements,
    check_hard_limits,
)


def test_empty_entitlement_groups_are_denied() -> None:
    job = make_query_message(entitlements=make_entitlements(groups=[]))

    refusal = check_entitlements(job)

    assert refusal is not None
    assert refusal.reason_code == ENTITLEMENT_DENIED
    assert refusal.hint


def test_non_empty_entitlement_groups_pass() -> None:
    assert check_entitlements(make_query_message()) is None


def test_an_oversized_question_is_context_too_large() -> None:
    job = QueryMessage.model_construct(question="x" * 2001, chatContext=[])

    refusal = check_hard_limits(job)

    assert refusal is not None
    assert refusal.reason_code == CONTEXT_TOO_LARGE


def test_too_many_chat_turns_are_context_too_large() -> None:
    job = QueryMessage.model_construct(
        question="q",
        chatContext=[ChatTurn(role="user", text="turn")] * 7,
    )

    refusal = check_hard_limits(job)

    assert refusal is not None
    assert refusal.reason_code == CONTEXT_TOO_LARGE


def test_a_total_input_over_the_budget_is_context_too_large() -> None:
    job = make_query_message(
        question="q",
        chatContext=[ChatTurn(role="user", text="x" * 2001)] * 6,
    )

    refusal = check_hard_limits(job)

    assert refusal is not None
    assert refusal.reason_code == CONTEXT_TOO_LARGE


def test_a_question_without_any_alphanumeric_character_is_out_of_scope() -> None:
    refusal = check_complexity("?!")

    assert refusal is not None
    assert refusal.reason_code == OUT_OF_SCOPE


def test_more_than_three_question_marks_is_too_complex() -> None:
    refusal = check_complexity("What is A? What is B? What is C? What is D?")

    assert refusal is not None
    assert refusal.reason_code == TOO_COMPLEX


def test_three_question_marks_are_allowed() -> None:
    assert check_complexity("What is A? What is B? What is C?") is None
