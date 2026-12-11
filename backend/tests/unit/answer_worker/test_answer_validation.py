from __future__ import annotations

from rag.answer_worker.business.validation import validate_answer

CITATIONS = {"1": "0000000000000001", "2": "0000000000000002"}


def test_a_cited_answer_with_allowed_placeholders_is_valid() -> None:
    result = validate_answer("<Person_17> is not liable [1].", ["<Person_17>"], CITATIONS)

    assert result.ok is True
    assert result.reason is None


def test_an_empty_answer_is_invalid() -> None:
    result = validate_answer("   ", [], CITATIONS)

    assert result.ok is False
    assert result.reason == "EMPTY_ANSWER"


def test_an_answer_without_a_citation_is_invalid() -> None:
    result = validate_answer("<Person_17> is not liable.", ["<Person_17>"], CITATIONS)

    assert result.ok is False
    assert result.reason == "MISSING_CITATION"


def test_an_unknown_citation_is_invalid() -> None:
    result = validate_answer("<Person_17> is not liable [3].", ["<Person_17>"], CITATIONS)

    assert result.ok is False
    assert result.reason == "UNKNOWN_CITATION"


def test_an_unlisted_placeholder_is_invalid() -> None:
    result = validate_answer("<Person_99> is not liable [1].", ["<Person_17>"], CITATIONS)

    assert result.ok is False
    assert result.reason == "UNKNOWN_PLACEHOLDER"


def test_a_temporary_placeholder_is_valid_when_allowed() -> None:
    result = validate_answer("<Person_t1> is not liable [2].", ["<Person_t1>"], CITATIONS)

    assert result.ok is True
