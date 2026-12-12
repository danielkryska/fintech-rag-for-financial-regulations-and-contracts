"""Final risk tier: the stage-2 evidence check (ADR-0022, proposed).

A low provisional tier survives only when the reranker ran and did not fall
back, its top-1 score and margin clear the thresholds, every selected passage
comes from a general-class document, and no placeholder key occurs in a
passage. Anything else is promoted to standard; uncertainty never routes low.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from rag.context_builder.business.models import PassageCandidate
from rag.contracts.dtos import ProvisionalTier, SearchInfo

RiskTier = Literal["low", "standard"]
EVIDENCE_VERSION = "evidence-v1"
DEFAULT_MIN_TOP_SCORE = 0.30
DEFAULT_MIN_MARGIN = 0.05
_PLACEHOLDER = re.compile(r"<[A-Za-z]+_(?:t)?[0-9]+>")

STANDARD_PROVISIONAL = "STANDARD_PROVISIONAL"
RERANK_NOT_APPLIED = "RERANK_NOT_APPLIED"
RETRIEVAL_DEGRADED = "RETRIEVAL_DEGRADED"
LOW_TOP_SCORE = "LOW_TOP_SCORE"
LOW_MARGIN = "LOW_MARGIN"
NON_GENERAL_CLASS = "NON_GENERAL_CLASS"
PLACEHOLDER_IN_PASSAGE = "PLACEHOLDER_IN_PASSAGE"
GENERAL_ONLY = "GENERAL_ONLY"


@dataclass(frozen=True, slots=True)
class TierDecision:
    tier: RiskTier
    reasons: tuple[str, ...]
    promoted: bool


def risk_tier(provisional: ProvisionalTier | None) -> RiskTier:
    return provisional.tier if provisional is not None else "standard"


def evidence_tier(
    provisional: ProvisionalTier | None,
    passages: Sequence[PassageCandidate],
    search: SearchInfo | None,
    *,
    min_top_score: float,
    min_margin: float,
) -> TierDecision:
    if risk_tier(provisional) != "low":
        return TierDecision("standard", (STANDARD_PROVISIONAL,), False)

    reasons: list[str] = []
    if search is None:
        reasons.append("NO_SEARCH_INFO")
    else:
        if search.rerank != "applied":
            reasons.append(RERANK_NOT_APPLIED)
        if search.degraded:
            reasons.append(RETRIEVAL_DEGRADED)
        if search.top1 < min_top_score:
            reasons.append(LOW_TOP_SCORE)
        if search.margin < min_margin:
            reasons.append(LOW_MARGIN)
    if any(candidate.doc_class != "general" for candidate in passages):
        reasons.append(NON_GENERAL_CLASS)
    if any(_PLACEHOLDER.search(candidate.text) for candidate in passages):
        reasons.append(PLACEHOLDER_IN_PASSAGE)
    if reasons:
        return TierDecision("standard", tuple(reasons), True)
    return TierDecision("low", (GENERAL_ONLY,), False)


__all__ = ["EVIDENCE_VERSION", "RiskTier", "TierDecision", "evidence_tier", "risk_tier"]
