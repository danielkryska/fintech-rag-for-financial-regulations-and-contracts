"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ProvisionalTier(BaseModel):
    """Risk tier assigned during query preparation. The context builder may promote a low tier to
    standard after retrieval.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    tier: Literal["low", "standard"]
    reasons: list[str] = Field(max_length=8)
    confidence: float = Field(ge=0, le=1)
    classifierVersion: str | None = Field(default=None, min_length=1, max_length=64)
