from __future__ import annotations

from typing import Literal

RiskTier = Literal["low", "standard"]


def attempt_models(
    tier: RiskTier,
    *,
    standard_model: str | None,
    low_model: str,
) -> tuple[tuple[str | None, bool], ...]:
    if tier == "low":
        return ((low_model, False), (standard_model, True))
    return ((standard_model, False), (standard_model, False))


__all__ = ["attempt_models"]
