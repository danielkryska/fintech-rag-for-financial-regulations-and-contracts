"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Manifest(BaseModel):
    """Processed-store manifest for one document version, written when the version reaches
    PROCESSED. Consumers fetch it by the pointer in FileProcessedEvent and use it to plan
    embedding and indexing.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    docId: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    aclGroups: list[str] = Field(min_length=1, max_length=16)
    docClass: Literal["general", "regulated", "client"]
    chunkCount: int = Field(ge=0)
    contentHashes: dict[str, str]
