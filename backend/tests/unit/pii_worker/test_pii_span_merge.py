from __future__ import annotations

from rag.pii_worker.business.models import DetectedSpan, EntityType, Layer
from rag.pii_worker.business.span_merge import merge_spans


def _span(
    start: int,
    end: int,
    entity_type: EntityType,
    layer: Layer,
) -> DetectedSpan:
    return DetectedSpan(start=start, end=end, type=entity_type, score=1.0, layer=layer)


def test_a_rule_span_wins_a_fully_covered_ner_span() -> None:
    text = "mail anna@example.ch now"
    email = _span(5, 20, EntityType.EMAIL, Layer.RULE)
    ner_org = _span(5, 20, EntityType.ORGANIZATION, Layer.NER)

    mentions = merge_spans(text, [[email], [ner_org]])

    assert len(mentions) == 1
    assert mentions[0].type is EntityType.EMAIL
    assert mentions[0].text == "anna@example.ch"


def test_a_rule_span_clips_a_longer_ner_span_instead_of_losing_the_name() -> None:
    text = "Jean Dupont jean.dupont@example.ch"
    email_start = text.index("jean.")
    email = _span(email_start, len(text), EntityType.EMAIL, Layer.RULE)
    ner_person = _span(0, len(text), EntityType.PERSON, Layer.NER)

    mentions = merge_spans(text, [[email], [ner_person]])

    assert [(mention.type, mention.text) for mention in mentions] == [
        (EntityType.PERSON, "Jean Dupont "),
        (EntityType.EMAIL, "jean.dupont@example.ch"),
    ]


def test_a_punctuation_only_residual_is_dropped() -> None:
    text = "a@b.ch -"
    email = _span(0, 6, EntityType.EMAIL, Layer.RULE)
    ner_org = _span(0, 9, EntityType.ORGANIZATION, Layer.NER)

    mentions = merge_spans(text, [[email], [ner_org]])

    assert [mention.type for mention in mentions] == [EntityType.EMAIL]


def test_a_longer_rule_span_wins_its_overlap() -> None:
    text = "756.1234.5678.97"
    ahv = _span(0, 16, EntityType.AHV, Layer.RULE)
    phone = _span(0, 11, EntityType.PHONE, Layer.RULE)

    mentions = merge_spans(text, [[ahv, phone]])

    assert [mention.type for mention in mentions] == [EntityType.AHV]


def test_non_overlapping_spans_are_sorted_by_position() -> None:
    text = "Anna Meier paid anna@example.ch"
    person = _span(0, 10, EntityType.PERSON, Layer.NER)
    email = _span(16, 31, EntityType.EMAIL, Layer.RULE)

    mentions = merge_spans(text, [[email], [person]])

    assert [mention.type for mention in mentions] == [EntityType.PERSON, EntityType.EMAIL]


def test_out_of_bounds_spans_are_dropped() -> None:
    text = "short"
    inside = _span(0, 5, EntityType.PERSON, Layer.NER)
    beyond = _span(3, 99, EntityType.ADDRESS, Layer.NER)

    mentions = merge_spans(text, [[inside, beyond]])

    assert [mention.text for mention in mentions] == ["short"]
