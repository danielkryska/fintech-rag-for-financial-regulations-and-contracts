from __future__ import annotations

from rag.contracts.dtos import ChatTurn
from rag.query_prep.business.followup import resolve_followup


def test_a_question_without_context_is_unchanged() -> None:
    standalone, resolved = resolve_followup("When is it not liable?", [])

    assert standalone == "When is it not liable?"
    assert resolved is False


def test_a_pronoun_follow_up_is_prefixed_with_the_last_user_turn() -> None:
    context = [ChatTurn(role="user", text="I am reviewing the supplier agreement.")]

    standalone, resolved = resolve_followup("When is it not liable?", context)

    assert standalone == "I am reviewing the supplier agreement. When is it not liable?"
    assert resolved is True


def test_a_follow_up_opener_is_prefixed() -> None:
    context = [ChatTurn(role="user", text="The notice period is thirty days.")]

    standalone, resolved = resolve_followup("And what about termination?", context)

    assert standalone == "The notice period is thirty days. And what about termination?"
    assert resolved is True


def test_a_standalone_question_is_not_prefixed() -> None:
    context = [ChatTurn(role="user", text="I am reviewing the supplier agreement.")]

    standalone, resolved = resolve_followup("What is the notice period?", context)

    assert standalone == "What is the notice period?"
    assert resolved is False


def test_a_long_question_is_not_treated_as_a_follow_up() -> None:
    context = [ChatTurn(role="user", text="Context.")]
    question = "What is it " + "x" * 200

    standalone, resolved = resolve_followup(question, context)

    assert standalone == question
    assert resolved is False


def test_only_assistant_turns_do_not_resolve_a_follow_up() -> None:
    context = [ChatTurn(role="assistant", text="The supplier is liable.")]

    standalone, resolved = resolve_followup("When is it not liable?", context)

    assert standalone == "When is it not liable?"
    assert resolved is False


def test_a_blank_prior_turn_does_not_resolve_a_follow_up() -> None:
    context = [ChatTurn(role="user", text="   ")]

    standalone, resolved = resolve_followup("When is it liable?", context)

    assert standalone == "When is it liable?"
    assert resolved is False


def test_the_standalone_question_is_capped_at_two_thousand_characters() -> None:
    context = [ChatTurn(role="user", text="x" * 1990)]
    question = "When is it liable?"

    standalone, resolved = resolve_followup(question, context)

    assert resolved is True
    assert len(standalone) <= 2000
    assert standalone.endswith(question)
