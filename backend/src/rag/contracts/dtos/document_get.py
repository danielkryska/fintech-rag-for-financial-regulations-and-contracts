"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rag.contracts.dtos.document_status import DocumentStatus
from rag.contracts.dtos.processing_step import ProcessingStep


class DocumentGet(BaseModel):
    """Metadata for one document record, readable by an entitled caller. The DynamoDB document
    record is the source of truth.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    filename: str = Field(min_length=1, max_length=255)
    sizeBytes: int = Field(ge=1, le=52428800)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    mime: str = Field(min_length=1, max_length=127)
    aclGroups: list[str] = Field(min_length=1, max_length=16)
    docClass: Literal["general", "regulated", "client"]
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    status: DocumentStatus
    archived: bool
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    currentStep: ProcessingStep | None = None
    attempts: int | None = Field(default=None, ge=0)
    startedAt: str | None = None
    updatedAt: str
    uploaderId: str = Field(min_length=1, max_length=128)

    @field_validator("attempts", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value: Any) -> Any:
        """Optional non-null fields accept absence but reject explicit null."""
        if value is None:
            raise ValueError("must not be null")
        return value
