"""Final risk tier for C5: copy the stage-1 provisional tier.

Stage-2 escalation (ADR-0022, proposed) is not calibrated yet; the context
builder records that it copied the provisional value and leaves promotion to C6.
"""

from __future__ import annotations

from typing import Literal

from rag.contracts.dtos import ProvisionalTier

RiskTier = Literal["low", "standard"]


def risk_tier(provisional: ProvisionalTier | None) -> RiskTier:
    return provisional.tier if provisional is not None else "standard"
