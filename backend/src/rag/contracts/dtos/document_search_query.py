"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rag.contracts.dtos.document_status import DocumentStatus


class DocumentSearchQuery(BaseModel):
    """Query parameters of GET /documents. The caller's tenant and ACL groups are always applied
    server-side.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    q: str | None = Field(default=None, max_length=200)
    status: DocumentStatus | None = None

    @field_validator("q", "status", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value: Any) -> Any:
        """Optional non-null fields accept absence but reject explicit null."""
        if value is None:
            raise ValueError("must not be null")
        return value
