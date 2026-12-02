"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DocumentArchiveRequest(BaseModel):
    """Body of DELETE /documents/{docId}. Archival is never a hard delete (ADR-0006); the reason
    code is recorded in the audit entry.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
