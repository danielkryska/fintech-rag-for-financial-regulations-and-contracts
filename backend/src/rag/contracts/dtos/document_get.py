"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.document_status import DocumentStatus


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
    currentStep: str | None = Field(default=None, min_length=1, max_length=64)
    updatedAt: str
    uploaderId: str = Field(min_length=1, max_length=128)
