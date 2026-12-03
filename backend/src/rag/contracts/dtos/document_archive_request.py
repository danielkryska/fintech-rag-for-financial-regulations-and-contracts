"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DocumentArchiveRequest(BaseModel):
    """Body of DELETE /documents/{docId}. Archival is never a hard delete (ADR-0006); the reason
    code is recorded in the audit entry.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")

    @field_validator("reasonCode", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value: Any) -> Any:
        """Optional non-null fields accept absence but reject explicit null."""
        if value is None:
            raise ValueError("must not be null")
        return value
