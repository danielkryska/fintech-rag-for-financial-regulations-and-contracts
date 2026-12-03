"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DocumentCreateResponse(BaseModel):
    """Response of POST /documents: the new record identifiers and the short-lived presigned PUT
    URL for the raw object.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    uploadUrl: str = Field(max_length=2048)
