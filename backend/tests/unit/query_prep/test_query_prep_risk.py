from __future__ import annotations

from query_prep_fakes import FixedClassifier

from rag.query_prep.business.risk_rules import (
    ENTITY_PRESENT,
    FOLLOW_UP,
    INJECTION_FLAG,
    INTENT_RISK,
    LOOKUP_INTENT,
    MULTIPLE_SUBQUESTIONS,
    NO_LOW_SIGNAL,
    decide_tier,
    heuristic_classifier,
)


def _decide(question: str, **overrides):
    values = {
        "question": question,
        "entity_count": 0,
        "guard_label": "clean",
        "follow_up": False,
    }
    values.update(overrides)
    return decide_tier(**values)


def test_the_heuristic_classifier_recognizes_a_short_lookup() -> None:
    tier, confidence = heuristic_classifier("What is the deadline for KYC documents?")

    assert tier == "low"
    assert 0.0 <= confidence <= 1.0


def test_the_heuristic_classifier_falls_back_to_standard() -> None:
    tier, confidence = heuristic_classifier("Tell me about the supplier agreement")

    assert tier == "standard"
    assert confidence == 0.5


def test_a_confident_low_classifier_gives_the_low_tier() -> None:
    decision = _decide(
        "What is the deadline?",
        classifier=FixedClassifier("low", 0.9),
        threshold=0.6,
    )

    assert decision.tier == "low"
    assert decision.reasons == (LOOKUP_INTENT,)
    assert decision.confidence == 0.9


def test_a_low_confidence_classifier_falls_back_to_standard() -> None:
    decision = _decide(
        "What is the deadline?",
        classifier=FixedClassifier("low", 0.4),
        threshold=0.6,
    )

    assert decision.tier == "standard"
    assert decision.reasons == (NO_LOW_SIGNAL,)
    assert decision.confidence == 0.4


def test_an_entity_forces_the_standard_tier_without_calling_the_classifier() -> None:
    classifier = FixedClassifier("low", 0.99)

    decision = _decide(
        "What is the deadline for <Person_17>?", entity_count=1, classifier=classifier
    )

    assert decision.tier == "standard"
    assert decision.reasons == (ENTITY_PRESENT,)
    assert classifier.calls == []


def test_a_stripped_guard_flag_forces_the_standard_tier() -> None:
    decision = _decide("What is the deadline?", guard_label="stripped")

    assert decision.tier == "standard"
    assert decision.reasons == (INJECTION_FLAG,)


def test_a_resolved_follow_up_forces_the_standard_tier() -> None:
    decision = _decide("What is the deadline?", follow_up=True)

    assert decision.tier == "standard"
    assert decision.reasons == (FOLLOW_UP,)


def test_multiple_sub_questions_force_the_standard_tier() -> None:
    decision = _decide("What is A? What is B?")

    assert decision.tier == "standard"
    assert decision.reasons == (MULTIPLE_SUBQUESTIONS,)


def test_risk_intent_forces_the_standard_tier() -> None:
    decision = _decide("Must we report the breach?")

    assert decision.tier == "standard"
    assert decision.reasons == (INTENT_RISK,)
