from __future__ import annotations

import pytest

from rag.answer_worker.business.answer_schema import AnswerPayload
from rag.answer_worker.business.validation import validate_payload

CITATIONS = {"1": "0000000000000001", "2": "0000000000000002"}


def _payload(*segments: str, citations: list[int] | None = None) -> AnswerPayload:
    return AnswerPayload(segments=list(segments), citations=citations or [1])


def test_a_cited_answer_with_allowed_placeholders_is_valid() -> None:
    result = validate_payload(
        _payload("<Person_17> is not liable [1]."),
        ["<Person_17>"],
        CITATIONS,
    )

    assert result.ok is True
    assert result.reason is None


def test_an_empty_answer_is_invalid() -> None:
    result = validate_payload(_payload("   "), [], CITATIONS)

    assert result.ok is False
    assert result.reason == "EMPTY_ANSWER"


def test_an_answer_without_a_citation_is_invalid() -> None:
    payload = AnswerPayload.model_construct(segments=["No citation here."], citations=[])

    result = validate_payload(payload, [], CITATIONS)

    assert result.ok is False
    assert result.reason == "MISSING_CITATION"


def test_an_unknown_citation_is_invalid() -> None:
    result = validate_payload(
        _payload("<Person_17> is not liable [3].", citations=[3]),
        ["<Person_17>"],
        CITATIONS,
    )

    assert result.ok is False
    assert result.reason == "UNKNOWN_CITATION"


def test_an_unlisted_placeholder_is_invalid() -> None:
    result = validate_payload(
        _payload("<Person_99> is not liable [1]."),
        ["<Person_17>"],
        CITATIONS,
    )

    assert result.ok is False
    assert result.reason == "UNKNOWN_PLACEHOLDER"


def test_a_temporary_placeholder_is_valid_when_allowed() -> None:
    result = validate_payload(
        _payload("<Person_t1> is not liable [2].", citations=[2]),
        ["<Person_t1>"],
        CITATIONS,
    )

    assert result.ok is True


def test_a_valid_payload_passes() -> None:
    result = validate_payload(
        _payload("<Person_17> is liable [1].", citations=[1, 2]),
        ["<Person_17>"],
        CITATIONS,
    )

    assert result.ok is True


def test_a_payload_with_an_unknown_citation_fails() -> None:
    result = validate_payload(_payload("Text [3].", citations=[3]), [], CITATIONS)

    assert result.reason == "UNKNOWN_CITATION"


def test_a_payload_with_an_unlisted_placeholder_fails() -> None:
    result = validate_payload(_payload("<Person_99> is liable [1]."), ["<Person_17>"], CITATIONS)

    assert result.reason == "UNKNOWN_PLACEHOLDER"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Write to analyst@bank.ch [1].", "PII_EMAIL"),
        ("Transfer to CH9300762011623852957 [1].", "PII_IBAN"),
        ("AHV 756.1234.5678.90 [1].", "PII_AHV"),
        ("Call +41 44 123 45 67 [1].", "PII_PHONE"),
    ],
)
def test_pii_like_strings_are_rejected(text: str, reason: str) -> None:
    result = validate_payload(_payload(text), [], CITATIONS)

    assert result.ok is False
    assert result.reason == reason
