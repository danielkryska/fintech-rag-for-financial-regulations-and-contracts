"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.file_status import FileStatus
from rag.contracts.dtos.processing_step import ProcessingStep


class RetryResponse(BaseModel):
    """Response of POST /documents/{docId}/retry: the document status after the failed step was
    reset and re-enqueued.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    status: FileStatus
    currentStep: ProcessingStep | None = None
    attempts: int = Field(ge=0)
    updatedAt: str
