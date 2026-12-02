"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.document_get import DocumentGet


class DocumentList(BaseModel):
    """A page of document records visible to the caller after tenant and ACL filtering."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[DocumentGet]
    total: int = Field(ge=0)
