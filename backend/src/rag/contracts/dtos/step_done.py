"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.processing_step import ProcessingStep


class StepDone(BaseModel):
    """Completion or failure notice a processing worker sends to the orchestrator when one
    pipeline step ends. The body carries ids and codes only; artifacts are fetched by pointer.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    step: ProcessingStep
    outcome: Literal["succeeded", "failed"]
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    outputKey: str | None = Field(default=None, min_length=1, max_length=1024)
