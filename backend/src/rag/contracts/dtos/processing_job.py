"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.processing_step import ProcessingStep


class ProcessingJob(BaseModel):
    """Job the orchestrator enqueues for one pipeline step. It points at the input artifact; the
    worker derives its output key from the documented convention for the step.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    step: ProcessingStep
    sourceKey: str = Field(min_length=1, max_length=1024)
    attempt: int = Field(ge=1)
