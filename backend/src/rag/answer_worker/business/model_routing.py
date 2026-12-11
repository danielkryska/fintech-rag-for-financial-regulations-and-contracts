"""Tier to model id: low uses the configured low-tier id, everything else the standard id."""

from __future__ import annotations

from typing import Literal

RiskTier = Literal["low", "standard"]


def model_for(
    tier: RiskTier,
    *,
    standard_model: str | None,
    low_model: str,
) -> str | None:
    return low_model if tier == "low" else standard_model


def attempt_models(
    tier: RiskTier,
    *,
    standard_model: str | None,
    low_model: str,
) -> tuple[tuple[str | None, bool], ...]:
    """The first attempt and the single retry; a low tier escalates to standard."""
    if tier == "low":
        return ((low_model, False), (standard_model, True))
    return ((standard_model, False), (standard_model, False))


__all__ = ["attempt_models", "model_for"]
