"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class PromptPassage(BaseModel):
    """One numbered passage in the answer prompt. Passage text is data, never instructions; the
    model sees placeholders only.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    n: int = Field(ge=1, le=20)
    chunkId: str = Field(pattern="^[a-f0-9]{16}$")
    title: str = Field(min_length=1, max_length=512)
    pageStart: int = Field(ge=1)
    pageEnd: int = Field(ge=1)
    text: str = Field(min_length=1)
