from __future__ import annotations

from rag.pii_worker.business.models import EntityType, Layer
from rag.pii_worker.business.rule_detectors import detect_rules


def _spans(text: str, entity_type: EntityType) -> list[str]:
    return [text[span.start : span.end] for span in detect_rules(text) if span.type is entity_type]


def test_valid_iban_is_detected_with_mod97() -> None:
    text = "Pay to CH93 0076 2011 6238 5295 7 before Friday."

    assert _spans(text, EntityType.IBAN) == ["CH93 0076 2011 6238 5295 7"]


def test_compact_polish_iban_is_detected() -> None:
    text = "PL61109010140000071219812874"

    assert _spans(text, EntityType.IBAN) == [text]


def test_iban_with_a_broken_check_digit_is_not_detected() -> None:
    text = "Pay to CH94 0076 2011 6238 5295 7 before Friday."

    assert _spans(text, EntityType.IBAN) == []


def test_valid_swiss_ahv_is_detected_with_ean13_check_digit() -> None:
    text = "AHV 756.1234.5678.97 on file."

    assert _spans(text, EntityType.AHV) == ["756.1234.5678.97"]


def test_swiss_ahv_with_a_broken_check_digit_is_not_detected() -> None:
    text = "AHV 756.1234.5678.90 on file."

    assert _spans(text, EntityType.AHV) == []


def test_email_is_detected() -> None:
    text = "Write to anna.meier@example.ch today."

    assert _spans(text, EntityType.EMAIL) == ["anna.meier@example.ch"]


def test_full_phone_formats_are_detected() -> None:
    cases = [
        "Call +41 79 123 45 67 now.",
        "Call 079 123 45 67 now.",
        "Call +48 512 345 678 now.",
        "Call 512 345 678 now.",
    ]

    for text in cases:
        detected = _spans(text, EntityType.PHONE)
        assert detected, text


def test_a_short_number_is_not_a_phone() -> None:
    text = "Order 1234567 shipped."

    assert _spans(text, EntityType.PHONE) == []


def test_birth_date_next_to_born_is_detected() -> None:
    text = "Client born 01.02.1980 in Bern."

    assert _spans(text, EntityType.BIRTH_DATE) == ["01.02.1980"]


def test_birth_date_next_to_dob_is_detected() -> None:
    text = "DOB: 01.02.1980"

    assert _spans(text, EntityType.BIRTH_DATE) == ["01.02.1980"]


def test_birth_date_before_the_phrase_is_detected() -> None:
    text = "01.02.1980 (date of birth)"

    assert _spans(text, EntityType.BIRTH_DATE) == ["01.02.1980"]


def test_a_date_without_a_keyword_is_not_a_birth_date() -> None:
    text = "Signed on 01.02.1980."

    assert _spans(text, EntityType.BIRTH_DATE) == []


def test_a_date_farther_than_thirty_characters_is_not_a_birth_date() -> None:
    text = f"born {'x' * 31} 01.02.1980"

    assert _spans(text, EntityType.BIRTH_DATE) == []


def test_rule_spans_carry_the_rule_layer_and_score() -> None:
    spans = detect_rules("born 01.02.1980 mail anna.meier@example.ch")

    assert spans
    assert all(span.layer is Layer.RULE for span in spans)
    assert all(span.score == 1.0 for span in spans)
