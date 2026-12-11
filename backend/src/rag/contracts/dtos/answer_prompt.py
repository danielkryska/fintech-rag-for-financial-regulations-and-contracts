"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.prompt_passage import PromptPassage


class AnswerPrompt(BaseModel):
    """Prompt handed to the answer worker. The allowed keys are the only placeholders the
    generated answer may contain.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    system: str = Field(min_length=1, max_length=4000)
    question: str = Field(min_length=1, max_length=2000)
    passages: list[PromptPassage] = Field(min_length=1, max_length=20)
    allowedKeys: list[str] = Field(max_length=64)
