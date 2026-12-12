"""Stage-1 provisional risk tier: deterministic rules plus a classifier hook.

Rules that prove a higher-risk intent always win over a low-tier classifier
result.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

Tier = Literal["low", "standard"]
Classifier = Callable[[str], tuple[Tier, float]]

DEFAULT_THRESHOLD = 0.6
MAX_LOW_QUESTION_CHARS = 120
CLASSIFIER_VERSION = "rules-v1"

ENTITY_PRESENT = "ENTITY_PRESENT"
INJECTION_FLAG = "INJECTION_FLAG"
FOLLOW_UP = "FOLLOW_UP"
MULTIPLE_SUBQUESTIONS = "MULTIPLE_SUBQUESTIONS"
INTENT_RISK = "INTENT_RISK"
LOOKUP_INTENT = "LOOKUP_INTENT"
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
NO_LOW_SIGNAL = "NO_LOW_SIGNAL"

_INTENT_RISK = re.compile(
    r"\b(?:may we|must|should|ought|compare|comparison|how much|advice|"
    r"lawful|liable|liability|obligation|interpret|breach|penalt(?:y|ies))\b",
    re.IGNORECASE,
)
_LOOKUP_INTENT = re.compile(
    r"\b(?:what is|what's|define|definition|deadline|when is|who is|"
    r"contact|procedure|where can|how do i|how to)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TierDecision:
    tier: Tier
    reasons: tuple[str, ...]
    confidence: float


def heuristic_classifier(question: str) -> tuple[Tier, float]:
    if (
        len(question) <= MAX_LOW_QUESTION_CHARS
        and question.count("?") <= 1
        and _LOOKUP_INTENT.search(question)
    ):
        return "low", 0.82
    return "standard", 0.5


def decide_tier(  # noqa: PLR0911, PLR0913 - one early return per risk signal
    *,
    question: str,
    entity_count: int,
    guard_label: str,
    follow_up: bool,
    classifier: Classifier = heuristic_classifier,
    threshold: float = DEFAULT_THRESHOLD,
) -> TierDecision:
    if entity_count:
        return TierDecision("standard", (ENTITY_PRESENT,), 0.9)
    if guard_label != "clean":
        return TierDecision("standard", (INJECTION_FLAG,), 0.9)
    if follow_up:
        return TierDecision("standard", (FOLLOW_UP,), 0.9)
    if question.count("?") > 1:
        return TierDecision("standard", (MULTIPLE_SUBQUESTIONS,), 0.9)
    if _INTENT_RISK.search(question):
        return TierDecision("standard", (INTENT_RISK,), 0.9)
    try:
        tier, confidence = classifier(question)
    except Exception:  # the model cannot run: keep the rules tier and record why
        tier, confidence = heuristic_classifier(question)
        if tier == "low" and confidence >= threshold:
            return TierDecision("low", (MODEL_UNAVAILABLE, LOOKUP_INTENT), confidence)
        return TierDecision("standard", (MODEL_UNAVAILABLE, NO_LOW_SIGNAL), confidence)
    if tier == "low" and confidence >= threshold:
        return TierDecision("low", (LOOKUP_INTENT,), confidence)
    return TierDecision("standard", (NO_LOW_SIGNAL,), confidence)
