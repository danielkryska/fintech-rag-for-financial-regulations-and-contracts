"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class StreamUsage(BaseModel):
    """Token and cost usage reported on the final stream event so the edge can account for the
    answer.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    tokensIn: int = Field(ge=0)
    tokensOut: int = Field(ge=0)
    model: str = Field(min_length=1, max_length=128)
    costUsd: float | None = Field(default=None, ge=0)
