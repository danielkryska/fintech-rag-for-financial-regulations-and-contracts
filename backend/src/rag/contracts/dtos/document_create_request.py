"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentCreateRequest(BaseModel):
    """Body of POST /documents. Tenant, uploader, docId, version, and status are assigned server-
    side from the caller's token.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    filename: str = Field(min_length=1, max_length=255)
    sizeBytes: int = Field(ge=1, le=52428800)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    mime: Literal["application/pdf"]
    aclGroups: list[str] = Field(min_length=1, max_length=16)
    docClass: Literal["general", "regulated", "client"]
