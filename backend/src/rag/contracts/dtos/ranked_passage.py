"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RankedPassage(BaseModel):
    """One fused search result. The retrieve worker keeps at most twenty candidates and the
    context builder fetches the text by chunk id.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunkId: str = Field(pattern="^[a-f0-9]{16}$")
    parentId: str = Field(pattern="^[a-f0-9]{16}$")
    rank: int = Field(ge=1, le=20)
    score: float
    foundBy: list[Literal["bm25", "dense"]] = Field(min_length=1, max_length=2)
